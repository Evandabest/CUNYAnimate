"""Production generation worker for the local Flask service.

Plans a storyboard from the job's approved evidence (CA-204, OpenAI), narrates it
(Edge Read Aloud or the macOS voice) and renders it by screenshotting a local
chalkboard page in headless Chrome and muxing with FFmpeg (or, with
CUNYANIMATE_RENDERER=toolkit, the pinned Remotion toolkit). The service loads it when CUNYANIMATE_WORKER=live; otherwise jobs fail
with worker_unavailable as before.

Only the question and approved excerpts go to OpenAI, and only narration text goes
to the speech provider. Failure codes reaching the service are the fixed job codes;
provider and process text never leave this module.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import wave

from .ca204.openai_planner import OpenAIResponsesClient, OpenAIStoryboardPlanner
from .ca204.storyboard import OutputBudget, PlanningError
from .ca304.frames import FrameRenderer
from .ca304.hyperframes import HYPERFRAMES_CLI, HyperFramesRenderer
from .ca304.limits import WorkerLimits
from .ca304.toolkit import ToolkitRenderer
from .ca304.worker import RenderCancelled, render_storyboard

DEFAULT_BROWSER = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# The CA-304 defaults (180 s render) fit ~7 s benchmark clips. Real answers run one to
# three minutes; the screenshot renderer needs seconds, the Remotion toolkit minutes.
SERVICE_LIMITS = WorkerLimits(
    workspace_bytes=2 * 1024 * 1024 * 1024,
    synthesis_seconds=10 * 60,
    render_seconds=30 * 60,
    validation_seconds=5 * 60,
)

# Renderer progress names -> the service's job stages.
_STAGE = {"synthesizing": "synthesis", "timing": "timing", "rendering": "rendering", "validating": "validation"}
# Job error code for a failure while in each service stage.
_FAILURE = {
    "planning": "script_invalid", "synthesis": "narration_failed", "timing": "narration_failed",
    "rendering": "render_failed", "validation": "output_invalid",
}


class LocalSpeech:
    """The built-in macOS voice. Nothing leaves the device."""

    name = "macOS Samantha"

    def synthesize(self, text, destination, checkpoint):
        checkpoint()
        subprocess.run(
            ["/usr/bin/say", "-v", "Samantha", "-o", destination, "--file-format=WAVE",
             "--data-format=LEI16@24000", text],
            check=True, timeout=60, capture_output=True, env={"PATH": os.defpath},
        )
        checkpoint()
        return []


def _speech(kind: str):
    if kind == "local":
        return LocalSpeech()
    if kind == "edge":
        from .ca504.edge_speech import EdgeSpeech
        return EdgeSpeech()
    raise ValueError("CUNYANIMATE_SPEECH must be 'edge' or 'local'.")


def _log(job_id: str, message: str) -> None:
    # Codes and stage names only: no question, excerpt, narration or provider text.
    print(f"[generation] job {job_id}: {message}", file=sys.stderr, flush=True)


@dataclass
class LiveWorker:
    planner: OpenAIStoryboardPlanner
    voice: object
    renderer: FrameRenderer | HyperFramesRenderer | ToolkitRenderer
    budget: OutputBudget = OutputBudget()
    limits: WorkerLimits = SERVICE_LIMITS

    @classmethod
    def from_env(cls, env=os.environ) -> "LiveWorker":
        key, model = env.get("OPENAI_API_KEY", ""), env.get("OPENAI_MODEL", "")
        if not key or not model:
            raise ValueError("Set OPENAI_API_KEY and OPENAI_MODEL for the live worker.")
        browser = Path(env.get("CUNYANIMATE_BROWSER", DEFAULT_BROWSER))
        if not browser.is_file():
            raise ValueError("Set CUNYANIMATE_BROWSER to a local Chrome or Chromium executable.")
        kind = env.get("CUNYANIMATE_RENDERER", "frames")
        if kind == "frames":
            renderer = FrameRenderer(browser)
        elif kind == "hyperframes":
            node = shutil.which("node", path=env.get("PATH"))
            if not node or not HYPERFRAMES_CLI.is_file():
                raise ValueError("Install Node and run npm ci --ignore-scripts in services/generation/ca304/hyperframes-runtime.")
            renderer = HyperFramesRenderer(browser, Path(node))
        elif kind == "toolkit":
            toolkit = Path(env.get("CUNYANIMATE_TOOLKIT", ""))
            if not (toolkit / "templates" / "lecture").is_dir():
                raise ValueError("Set CUNYANIMATE_TOOLKIT to the pinned agent-video-toolkit checkout.")
            renderer = ToolkitRenderer(toolkit, browser)
        else:
            raise ValueError("CUNYANIMATE_RENDERER must be 'frames', 'hyperframes', or 'toolkit'.")
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            raise ValueError("Install ffmpeg and ffprobe for the live worker.")
        return cls(
            planner=OpenAIStoryboardPlanner(model, OpenAIResponsesClient(key)),
            voice=_speech(env.get("CUNYANIMATE_SPEECH", "edge")),
            renderer=renderer,
        )

    def run(self, ctx) -> dict:
        # Imported here so services.generation stays importable without the API package.
        from cunyanimate_api.jobs import WorkerCancelled, WorkerError

        def checkpoint():
            if ctx.cancel.is_set():
                raise WorkerCancelled()

        stage = "planning"
        ctx.progress(stage)
        evidence = ctx.snapshot
        frozen = self.planner.plan(
            evidence, evidence["question"], self.budget, processing_permitted=True, checkpoint=checkpoint,
        )
        checkpoint()
        if isinstance(frozen, PlanningError):
            _log(ctx.job_id, f"planning failed: {frozen.code}")
            raise WorkerError("worker_failed" if frozen.code.startswith("generation_") else "script_invalid")

        def progress(name):
            nonlocal stage
            stage = _STAGE.get(name, stage)
            ctx.progress(stage)

        try:
            source_manifest = render_storyboard(
                frozen, ctx.workspace, self.voice, self.renderer,
                progress=progress, cancelled=ctx.cancel.is_set, limits=self.limits,
                fraction=getattr(ctx, "fraction", lambda done: None),
            )
        except RenderCancelled:
            raise WorkerCancelled() from None
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, wave.Error) as error:
            if ctx.cancel.is_set():
                raise WorkerCancelled() from None
            _log(ctx.job_id, f"{stage} failed: {type(error).__name__}")
            raise WorkerError(_FAILURE[stage]) from None

        data = json.loads(source_manifest.read_text(encoding="utf-8"))
        folder = source_manifest.parent.relative_to(ctx.workspace)
        duration = data["total_samples"] / data["sample_rate"]
        video_seconds = data["video_frames"] / data["fps"]
        _log(ctx.job_id, f"completed in {data['wall_seconds']:.1f}s with {self.voice.name}")
        return {
            "contract_version": "1.0.0", "job_id": ctx.job_id,
            "artifacts": {
                "video": {"path": str(folder / data["artifacts"]["video"]), "duration_seconds": video_seconds},
                "captions": {"path": str(folder / data["artifacts"]["captions"]), "duration_seconds": duration},
                "source_metadata": {"path": str(folder / "source-manifest.json")},
            },
            "duration_seconds": video_seconds,
        }
