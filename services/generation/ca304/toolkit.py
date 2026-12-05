"""Run the pinned Agent Video Toolkit lecture renderer in a private workspace."""

import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
from time import monotonic, sleep

from ..ca104.render import REVISION, use_system_fonts
from .limits import WorkerLimits, check_storage


def stop_process_group(process):
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        process.wait()
        return
    except PermissionError:
        # macOS reports EPERM when the group holds only exiting processes or a
        # sandbox denies the signal. Fall through to reap the leader.
        pass
    deadline = monotonic() + 0.5
    while monotonic() < deadline:
        process.poll()
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            break
        except PermissionError:
            # A macOS sandbox may deny group liveness probes.
            pass
        sleep(0.05)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    process.wait()


def supervise(command, cwd, log, checkpoint, timeout, stage, env=None, *, stdout=None):
    checkpoint()
    deadline = monotonic() + timeout
    with log.open("xb") as output:
        try:
            process = subprocess.Popen(
                command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=stdout or output,
                stderr=output, start_new_session=True,
                env=env if env is not None else {"PATH": os.defpath},
            )
        except OSError:
            raise RuntimeError(f"{stage} could not start. Check the installed worker tools.") from None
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
                    raise RuntimeError(f"{stage} exited with status {status}.")
                break
        finally:
            stop_process_group(process)
        checkpoint()


# Remotion serves staged assets over loopback. Use one OS policy for the
# renderer, its local browser, and encoder, including their descendants.
_MACOS_RENDER_PROFILE = """(version 1)
(allow default)
(deny network*)
(allow network-inbound network-bind (local ip "localhost:*"))
(allow network-outbound (remote ip "localhost:*"))
(allow network-bind network-inbound (local unix-socket (subpath (param "WORKSPACE"))))
(allow network-outbound (remote unix-socket (subpath (param "WORKSPACE"))))
(deny file-write*)
(allow file-write* (subpath (param "WORKSPACE")) (literal "/dev/null"))
"""

# Apply the inherited per-file ceiling without preexec_fn in the service process.
_LIMIT_EXEC = """
import os, resource, sys
limit = int(sys.argv[1])
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
os.execv(sys.argv[2], sys.argv[2:])
"""


# Remotion normally detaches Chrome into a new process group. Keep its
# subprocesses in the supervised group even during browser startup.
_KEEP_RENDER_GROUP = """const childProcess = require('node:child_process');
const spawn = childProcess.spawn;
childProcess.spawn = function (command, args, options) {
  return spawn.call(this, command, args, options?.detached ? {...options, detached: false} : options);
};
"""


class ToolkitRenderer:
    def __init__(self, toolkit: Path, browser: Path, *, concurrency: int = 2):
        if type(concurrency) is not int or not 1 <= concurrency <= 16:
            raise ValueError("Render concurrency must be an integer from 1 to 16.")
        self.toolkit = toolkit.resolve()
        self.browser = browser.resolve()
        # Remotion screenshots every frame in headless Chrome; this is how many tabs do it at once.
        self.concurrency = concurrency

    def render(self, workspace, checkpoint, *, limits=WorkerLimits()):
        if sys.platform != "darwin":
            raise RuntimeError("Toolkit render isolation requires macOS.")
        git = shutil.which("git")
        node = shutil.which("node")
        if not git or not node or not self.browser.is_file():
            raise RuntimeError("Install Git, Node, and a local Chrome or Chromium executable.")
        try:
            revision = subprocess.run(
                [git, "-C", self.toolkit, "rev-parse", "HEAD"],
                capture_output=True, text=True, check=False, timeout=5, env={"PATH": os.defpath},
            )
        except (OSError, subprocess.TimeoutExpired):
            raise RuntimeError("Toolkit revision check failed.") from None
        if revision.returncode or revision.stdout.strip() != REVISION:
            raise RuntimeError(f"Expected Agent Video Toolkit revision {REVISION}.")
        template = self.toolkit / "templates" / "lecture"
        cli = template / "node_modules" / "@remotion" / "cli" / "remotion-cli.js"
        if not cli.is_file():
            raise RuntimeError("Run npm ci in the pinned toolkit's templates/lecture directory.")

        project = workspace / "projects" / "lecture"
        library = workspace / "lib"
        tmp = workspace / "tmp"
        home = tmp / "home"
        home.mkdir(parents=True)
        # Check the quota between copies as well as while Remotion is running.
        def copy(source, destination):
            checkpoint()
            if Path(source).stat().st_size > limits.workspace_bytes:
                raise RuntimeError("Worker workspace exceeded its storage limit.")
            result = shutil.copy2(source, destination)
            check_storage(workspace, limits.workspace_bytes)
            return result

        shutil.copytree(template, project, copy_function=copy,
                        ignore=shutil.ignore_patterns("node_modules", "out", "cast", "blender"))
        shutil.copytree(self.toolkit / "lib", library, copy_function=copy)
        use_system_fonts(library)
        use_sample_clock(library)
        dependencies = workspace / "node_modules"
        dependencies.symlink_to(template / "node_modules", target_is_directory=True)
        for name in ("lecture.json", "timeline.json"):
            shutil.copyfile(workspace / name, project / name)
        shutil.rmtree(project / "public" / "audio" / "scenes")
        shutil.copyfile(workspace / "narration.wav", project / "public" / "audio" / "narration.wav")

        def render_checkpoint():
            checkpoint()
            check_storage(workspace, limits.workspace_bytes, dependency_link=dependencies, allow_internal_links=True)

        preload = tmp / "keep-render-group.cjs"
        preload.write_text(_KEEP_RENDER_GROUP, encoding="utf-8")
        env = {
            "PATH": os.defpath, "HOME": str(home), "CFFIXED_USER_HOME": str(home),
            "TMPDIR": str(tmp), "MAC_CHROMIUM_TMPDIR": str(tmp), "CI": "1",
        }
        supervise(
            [sys.executable, "-I", "-c", _LIMIT_EXEC, str(limits.workspace_bytes),
             "/usr/bin/sandbox-exec", "-D", f"WORKSPACE={workspace}", "-p", _MACOS_RENDER_PROFILE,
             node, "--require", str(preload), str(cli), "render", "src/index.ts", "Lecture", "out/lecture.mp4",
             f"--browser-executable={self.browser}", f"--concurrency={self.concurrency}", "--scale=0.5", "--bundle-cache=false"],
            project, workspace / "render.log", render_checkpoint, limits.render_seconds, "Toolkit render", env,
        )
        (project / "out" / "lecture.mp4").replace(workspace / "lesson.mp4")
        dependencies.unlink()
        shutil.rmtree(project.parent)
        shutil.rmtree(library)
        shutil.rmtree(tmp)
        (workspace / "render.log").unlink()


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
