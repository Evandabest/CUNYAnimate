"""Run the pinned Agent Video Toolkit lecture renderer in a private workspace."""

import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
from time import monotonic, sleep

from ..ca104.render import REVISION, use_system_fonts


def stop_process_group(process):
    deadline = monotonic() + 3
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            break
        if sig == signal.SIGTERM:
            while monotonic() < deadline:
                process.poll()
                try:
                    os.killpg(process.pid, 0)
                except ProcessLookupError:
                    return
                except PermissionError:
                    # Some sandboxes deny signal-zero probes even for our group.
                    sleep(max(0, deadline - monotonic()))
                    break
                sleep(0.05)
    process.wait()


def supervise(command, cwd, log, checkpoint, timeout, stage, env=None):
    checkpoint()
    deadline = monotonic() + timeout
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            command, cwd=cwd, stdout=output, stderr=subprocess.STDOUT,
            start_new_session=True, env=env,
        )
        try:
            while True:
                checkpoint()
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise RuntimeError(f"{stage} timed out.")
                try:
                    status = process.wait(timeout=min(0.1, remaining))
                except subprocess.TimeoutExpired:
                    continue
                if status:
                    with log.open("rb") as diagnostics:
                        diagnostics.seek(-min(log.stat().st_size, 4096), os.SEEK_END)
                        tail = diagnostics.read().decode("utf-8", errors="replace")
                    raise RuntimeError(f"{stage} exited with status {status}.\n{tail.strip()}")
                return
        except BaseException:
            stop_process_group(process)
            raise


class ToolkitRenderer:
    def __init__(self, toolkit: Path, browser: Path):
        self.toolkit = toolkit.resolve()
        self.browser = browser.resolve()

    def render(self, workspace, checkpoint):
        revision = subprocess.run(
            ["git", "-C", self.toolkit, "rev-parse", "HEAD"],
            capture_output=True, text=True, check=False, timeout=10,
        )
        if revision.returncode or revision.stdout.strip() != REVISION:
            raise RuntimeError(f"Expected Agent Video Toolkit revision {REVISION}.")
        template = self.toolkit / "templates" / "lecture"
        if not (template / "node_modules" / ".bin" / "remotion").is_file():
            raise RuntimeError("Run npm ci in the pinned toolkit's templates/lecture directory.")
        if not self.browser.is_file():
            raise RuntimeError("Provide an installed Chrome or Chromium executable.")

        project = workspace / "projects" / "lecture"
        shutil.copytree(template, project, ignore=shutil.ignore_patterns("node_modules", "out", "cast", "blender"))
        library = workspace / "lib"
        shutil.copytree(self.toolkit / "lib", library)
        use_system_fonts(library)
        use_sample_clock(library)
        (project / "node_modules").symlink_to(template / "node_modules", target_is_directory=True)
        for name in ("lecture.json", "timeline.json"):
            shutil.copyfile(workspace / name, project / name)
        shutil.rmtree(project / "public" / "audio" / "scenes")
        shutil.copyfile(workspace / "narration.wav", project / "public" / "audio" / "narration.wav")

        # Keep Azure credentials out of the renderer environment.
        env = {key: value for key, value in os.environ.items() if not key.startswith("AZURE_SPEECH_")}
        supervise(
            ["npm", "run", "render", "--", f"--browser-executable={self.browser}", "--concurrency=2", "--scale=0.5"],
            project, workspace / "render.log", checkpoint, 180, "Toolkit render", env,
        )
        (project / "out" / "lecture.mp4").replace(workspace / "lesson.mp4")
        supervise(
            ["ffmpeg", "-v", "error", "-xerror", "-i", "lesson.mp4", "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"],
            workspace, workspace / "decode.log", checkpoint, 60, "MP4 decode", env,
        )
        shutil.rmtree(workspace / "projects")
        shutil.rmtree(library)


def use_sample_clock(library):
    path = library / "lecture" / "Lecture.tsx"
    source = path.read_text(encoding="utf-8")
    # One continuous PCM track preserves sample offsets inside the video. The
    # upstream lecture normally plays a separate MP3 at each rounded scene frame.
    source, count = re.subn(
        r"      \{L\.tl\.opening\?\.voice \? \(.*?(?=      <PropSounds)",
        "      <Audio src={staticFile('audio/narration.wav')} />\n",
        source, count=1, flags=re.DOTALL,
    )
    board = "<Seg from={from} to={until ?? L.N(n) - 20}>"
    if count != 1 or source.count(board) != 1:
        raise RuntimeError("The pinned lecture template does not match the CA-304 adapter.")
    # Hold the board through the spoken scene and switch at the measured frame.
    source = source.replace(board, "<Seg from={L.S(n)} to={until ?? L.N(n)} quiet cut={until === undefined}>")
    path.write_text(source, encoding="utf-8")

    chalk = library / "lecture" / "chalk.tsx"
    source = chalk.read_text(encoding="utf-8")
    for old, new in [
        ("whiteSpace: width ? 'normal' : 'nowrap',", "whiteSpace: width ? 'normal' : 'nowrap', overflowWrap: 'anywhere',"),
        ("quiet?: boolean; children: React.ReactNode }> = ({ from, to, quiet, children })",
         "quiet?: boolean; cut?: boolean; children: React.ReactNode }> = ({ from, to, quiet, cut, children })"),
        ("  if (frame < from || frame > to + 15) return null;",
         "  if (frame < from || frame > to + 15 || (cut && frame >= to)) return null;"),
    ]:
        if source.count(old) != 1:
            raise RuntimeError("The pinned chalkboard template does not match the CA-304 adapter.")
        source = source.replace(old, new)
    chalk.write_text(source, encoding="utf-8")
