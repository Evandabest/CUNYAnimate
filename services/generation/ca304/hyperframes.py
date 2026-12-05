"""Render the validated lesson board using HyperFrames' local frame-source API."""

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from .frames import HEIGHT, WIDTH, board_page, board_states
from .limits import WorkerLimits, check_storage
from .toolkit import _KEEP_RENDER_GROUP, _LIMIT_EXEC, _MACOS_RENDER_PROFILE, supervise


HYPERFRAMES_CLI = Path(__file__).with_name("hyperframes-runtime") / "node_modules/hyperframes/bin/hyperframes.mjs"

_PROFILE = _MACOS_RENDER_PROFILE + """
(deny file-read-data (subpath "/Users") (subpath "/private/tmp") (subpath "/private/var/folders"))
(allow file-read-data (subpath (param "WORKSPACE")) (subpath (param "DEPENDENCIES"))
  (literal (param "NODE")) (subpath (param "BROWSER")))
"""


def composition(lecture, timeline):
    fps = timeline["fps"]
    duration = timeline["totalFrames"] / fps
    root = (f'id="frame" data-composition-id="lesson" data-start="0" data-duration="{duration:.12f}" '
            f'data-width="{WIDTH}" data-height="{HEIGHT}" data-fps="{fps}" data-no-timeline')
    changes = json.dumps(board_states(timeline, lecture), separators=(",", ":"))
    frame_source = f"""
<script>
const changes = {changes};
window.__hyperframes.registerFrameSource({{
  element: document.getElementById('frame'),
  ready: window.boardReady,
  render(time) {{
    const frame = Math.round(time * {fps});
    drawState(changes.findLast(([start]) => start <= frame)[1]);
  }},
}});
</script>
"""
    page = board_page(lecture).replace("style-src", "font-src data:; style-src", 1)
    return page.replace('id="frame"', root, 1).replace("</body>", f"{frame_source}</body>", 1)


class HyperFramesRenderer:
    """Render visuals locally and mux the worker's original narration."""

    def __init__(self, browser: Path, node: Path):
        self.browser = browser.resolve()
        self.node = node.resolve()

    def render(self, workspace, checkpoint, *, limits=WorkerLimits()):
        if sys.platform != "darwin":
            raise RuntimeError("HyperFrames render isolation requires macOS.")
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise RuntimeError("Install FFmpeg for HyperFrames.")
        lecture = json.loads((workspace / "lecture.json").read_text(encoding="utf-8"))
        timeline = json.loads((workspace / "timeline.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="cunyanimate-hyperframes-") as directory:
            root = Path(directory).resolve()
            project, home = root / "project", root / "home"
            project.mkdir()
            home.mkdir()
            (project / "index.html").write_text(composition(lecture, timeline), encoding="utf-8")
            preload = root / "keep-render-group.cjs"
            preload.write_text(_KEEP_RENDER_GROUP, encoding="utf-8")
            browser_root = next((path for path in self.browser.parents if path.suffix == ".app"), self.browser)
            env = {
                "PATH": os.pathsep.join((str(Path(ffmpeg).parent), os.defpath)),
                "HOME": str(home), "CFFIXED_USER_HOME": str(home), "TMPDIR": str(root),
                "MAC_CHROMIUM_TMPDIR": str(root), "CI": "1",
                "HYPERFRAMES_BROWSER_PATH": str(self.browser),
                "HYPERFRAMES_CHROME_ENV_PASSTHROUGH": "CFFIXED_USER_HOME,MAC_CHROMIUM_TMPDIR",
                "HYPERFRAMES_CHROME_SANDBOX": "0",
                "HYPERFRAMES_NO_TELEMETRY": "1",
            }

            def check_render():
                checkpoint()
                check_storage(project, limits.workspace_bytes, allow_internal_links=True)

            video = project / "visuals.mp4"
            supervise(
                [sys.executable, "-I", "-c", _LIMIT_EXEC, str(limits.workspace_bytes),
                 "/usr/bin/sandbox-exec", "-D", f"WORKSPACE={root}",
                 "-D", f"DEPENDENCIES={HYPERFRAMES_CLI.parents[2].resolve()}",
                 "-D", f"NODE={self.node}", "-D", f"BROWSER={browser_root}", "-p", _PROFILE,
                 str(self.node), "--require", str(preload), str(HYPERFRAMES_CLI), "render",
                 "--output", str(video), "--workers", "2", "--no-browser-gpu", "--no-best-effort",
                 "--refuse-outside-files"],
                project, root / "render.log", check_render, limits.render_seconds, "HyperFrames render", env,
            )
            supervise(
                [ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-i", str(video),
                 "-protocol_whitelist", "file", "-i", str(workspace / "narration.wav"),
                 "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
                 "-movflags", "+faststart", str(workspace / "lesson.mp4")],
                workspace, root / "mux.log", checkpoint, limits.render_seconds, "HyperFrames audio mux",
            )
