"""Benchmark synthetic lessons from planning submission through validated MP4 staging."""

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import InvalidOperation
from importlib.metadata import PackageNotFoundError, version as package_version
import json
import os
from pathlib import Path
import platform
import subprocess
from time import monotonic
from traceback import extract_tb
import wave

from ..ca104.render import REVISION
from ..ca204.openai_planner import OpenAIResponsesClient, OpenAIStoryboardPlanner
from ..ca204.storyboard import OutputBudget, PlanningError
from ..ca304.limits import WorkerLimits
from ..ca304.toolkit import ToolkitRenderer
from ..ca304.worker import render_storyboard
from .corpus import REFERENCES, evidence_for, fixture_plan
from .edge_speech import EdgeSpeech
from .metrics import summarize
from .review import reference_checks


class LocalSpeech:
    name = "macOS Samantha"

    def synthesize(self, text, destination, checkpoint):
        checkpoint()
        subprocess.run(
            ["/usr/bin/say", "-v", "Samantha", "-o", destination, "--file-format=WAVE",
             "--data-format=LEI16@24000", text],
            check=True, timeout=20, capture_output=True, env={"PATH": os.defpath},
        )
        checkpoint()
        return []


class MeteredSpeech:
    def __init__(self, voice, usage):
        self.voice = voice
        self.name = voice.name
        self.usage = usage

    def synthesize(self, text, destination, checkpoint):
        checkpoint()
        # Count synthesis calls, including separate clips requested by the cue fallback.
        self.usage["requests"] += 1
        self.usage["submitted_characters"] += len(text)
        return self.voice.synthesize(text, destination, checkpoint)


def plan(case, evidence, budget, client, model, usage):
    if client is None:
        return fixture_plan(case, evidence, budget)

    def responses(payload):
        usage["requests"] += 1
        result = client(payload)
        if isinstance(result, dict) and isinstance(result.get("usage"), dict):
            if isinstance(result.get("id"), str):
                usage["response_id"] = result["id"]
            if isinstance(result.get("model"), str):
                usage["response_model"] = result["model"]
            for key in ("input_tokens", "output_tokens"):
                count = result["usage"].get(key)
                if type(count) is int and count >= 0:
                    usage[key] = count
            details = result["usage"].get("input_tokens_details")
            if isinstance(details, dict) and type(details.get("cached_tokens")) is int:
                usage["cached_input_tokens"] = details["cached_tokens"]
        return result

    return OpenAIStoryboardPlanner(model, responses).plan(
        evidence, evidence["question"], budget, processing_permitted=True,
    )


def run_attempt(case, submission, attempt, submitted, root, renderer, budget, limits, client, model, voice):
    attempt_id = f"{submission}-attempt-{attempt}"
    profile = root / attempt_id
    profile.mkdir(mode=0o700)
    evidence = evidence_for(case)
    row = {
        "case": case, "submission": submission, "attempt": attempt, "id": attempt_id,
        "status": "failed", "failure": None, "failure_stage": None, "failure_location": None,
        "stage_seconds": {}, "toolkit_render_seconds": None, "manifest": None, "reference_checks": None,
        "openai": {"requests": 0}, "speech": {"requests": 0, "submitted_characters": 0, "billable": False},
    }
    started = stage_started = monotonic()
    current_stage = "planning"

    def progress(next_stage):
        nonlocal current_stage, stage_started
        now = monotonic()
        elapsed = now - stage_started
        row["stage_seconds"][current_stage] = round(elapsed, 3)
        if current_stage == "rendering":
            row["toolkit_render_seconds"] = round(elapsed, 3)
        current_stage, stage_started = next_stage, now

    try:
        frozen = plan(case, evidence, budget, client, model, row["openai"])
        if isinstance(frozen, PlanningError):
            row["failure"] = frozen.code
        else:
            attempt_voice = MeteredSpeech(voice, row["speech"]) if client else voice
            path = render_storyboard(frozen, profile, attempt_voice, renderer, progress=progress, limits=limits)
            playable = monotonic()
            row.update(status="completed", manifest=str(path.relative_to(root)))
    except (OSError, ImportError, RuntimeError, ValueError, subprocess.SubprocessError, wave.Error) as error:
        # Record a stable, redacted category. Provider and process payloads stay out of reports.
        row["failure"] = type(error).__name__
        frame = extract_tb(error.__traceback__)[-1]
        row["failure_location"] = f"{Path(frame.filename).name}:{frame.lineno}"
    except KeyboardInterrupt:
        row["failure"] = "interrupted"

    if row["status"] == "completed":
        data = json.loads(path.read_text(encoding="utf-8"))
        row["toolkit_render_seconds"] = round(data["render_seconds"], 3)
        row["reference_checks"] = reference_checks(evidence, data, path.parent / data["artifacts"]["captions"])
        row["submission_seconds"] = round(playable - submitted, 3)
        ended = playable
    else:
        row["failure_stage"] = current_stage
        row["submission_seconds"] = None
        ended = monotonic()
    row["stage_seconds"][current_stage] = round(ended - stage_started, 3)
    row["attempt_seconds"] = round(ended - started, 3)
    return row


def version(*command, optional=False):
    try:
        return subprocess.check_output(command, stderr=subprocess.DEVNULL, text=True, timeout=10).strip().splitlines()[0]
    except (OSError, subprocess.SubprocessError, IndexError):
        if optional:
            return None
        raise


def run(options, parser):
    if options.repeat < 1 or options.retries < 0:
        parser.error("Repeat must be positive and retries must be nonnegative.")
    model = os.getenv("OPENAI_MODEL") if options.live else None
    speech_client_version = None
    client, voice = None, LocalSpeech()
    if options.live:
        key = os.getenv("OPENAI_API_KEY")
        if not key or not model:
            parser.error("Set OPENAI_API_KEY and OPENAI_MODEL to run a live synthetic benchmark.")
        try:
            speech_client_version = package_version("edge-tts")
        except PackageNotFoundError:
            parser.error("Install services/generation/ca504/requirements-live.txt for Edge Read Aloud.")
        voice = EdgeSpeech()
        client = OpenAIResponsesClient(key)

    budget, limits = OutputBudget(), WorkerLimits()
    renderer = ToolkitRenderer(options.toolkit, options.browser)
    if version("git", "-C", options.toolkit, "rev-parse", "HEAD") != REVISION:
        parser.error(f"Check out toolkit revision {REVISION}.")
    report = {
        "format_version": 1, "started_utc": datetime.now(timezone.utc).isoformat(),
        "boundary": "planner submission through validated worker staging",
        "configuration": {
            "commit": version("git", "rev-parse", "HEAD"),
            "os": platform.platform(), "arch": platform.machine(),
            "processor": version("sysctl", "-n", "machdep.cpu.brand_string", optional=True),
            "machine_model": version("sysctl", "-n", "hw.model", optional=True),
            "memory_bytes": version("sysctl", "-n", "hw.memsize", optional=True),
            "python": platform.python_version(), "node": version("node", "--version"),
            "browser": version(str(options.browser), "--version"), "ffmpeg": version("ffmpeg", "-version"),
            "toolkit_revision": REVISION, "render_slots": 2, "render_scale": 0.5, "bundle_cache": False,
            "openai_model": model, "openai_timeout_seconds": client.timeout_seconds if client else None,
            "speech_provider": "Microsoft Edge Read Aloud" if client else "macOS",
            "speech_voice": voice.name, "speech_client_version": speech_client_version,
            "planner_budget": asdict(budget), "worker_limits": asdict(limits),
            "mode": "live_synthetic" if client else "local_fixture", "repeats_per_case": options.repeat,
            "max_retries": options.retries, "concurrent_submissions": 1,
        },
        "attempts": [],
    }
    root = options.output.resolve()
    root.mkdir(mode=0o700)
    report_path = root / "report.json"
    cases = (options.case,) if options.case else REFERENCES
    for repetition in range(1, options.repeat + 1):
        for case in cases:
            submission = f"{case}-{repetition}"
            submitted = monotonic()
            for attempt in range(1, options.retries + 2):
                row = run_attempt(case, submission, attempt, submitted, root, renderer, budget, limits,
                                  client, model, voice)
                report["attempts"].append(row)
                report["summary"] = summarize(report["attempts"])
                temporary = report_path.with_suffix(".tmp")
                temporary.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                temporary.replace(report_path)
                print(f'{row["id"]} {row["status"]} ({row["attempt_seconds"]:.3f}s)', flush=True)
                if row["failure"] == "interrupted":
                    return 130
                if row["status"] == "completed":
                    break
    print(report_path)
    return int(report["summary"]["completed"] != report["summary"]["submissions"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    bench = commands.add_parser("run")
    bench.add_argument("toolkit", type=Path)
    bench.add_argument("--browser", type=Path, required=True)
    bench.add_argument("--output", type=Path, required=True, help="A new directory for report and media.")
    bench.add_argument("--case", choices=REFERENCES)
    bench.add_argument("--repeat", type=int, default=2)
    bench.add_argument("--retries", type=int, default=0)
    bench.add_argument("--live", action="store_true", help="Use OpenAI and Microsoft Edge Read Aloud on synthetic data.")
    summary = commands.add_parser("summarize")
    summary.add_argument("report", type=Path)
    summary.add_argument("--cost-evidence", type=Path)
    options = parser.parse_args()
    try:
        if options.command == "run":
            return run(options, bench)
        data = json.loads(options.report.read_text(encoding="utf-8"))
        costs = json.loads(options.cost_evidence.read_text(encoding="utf-8")) if options.cost_evidence else None
        print(json.dumps(summarize(data["attempts"], costs), indent=2))
        return 0
    except (OSError, KeyError, TypeError, ValueError, InvalidOperation, subprocess.SubprocessError) as error:
        parser.exit(1, f"CA-504: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
