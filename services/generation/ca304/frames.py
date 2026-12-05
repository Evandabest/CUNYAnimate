"""Render a lesson by screenshotting a local chalkboard page in headless Chrome and muxing with FFmpeg.

This replaces the Remotion toolkit for the app's worker. The board is plain HTML/SVG built from
lecture.json and timeline.json. Chrome is driven over --remote-debugging-pipe (no network port)
inside the same macOS sandbox profile the toolkit used, and a screenshot is taken only when the
board changes. FFmpeg repeats each screenshot for as many frames as it stays on screen, so the
video has exactly timeline["totalFrames"] frames at timeline["fps"] next to narration.wav.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
from time import monotonic

from .toolkit import _MACOS_RENDER_PROFILE, stop_process_group

WIDTH, HEIGHT = 1280, 720
BOARD_WIDTH, BOARD_HEIGHT = 1920, 1080  # lecture.json coordinates
JPEG_QUALITY = 90
_COMMAND_SECONDS = 30


class ChromePipe:
    """Minimal Chrome DevTools Protocol client over --remote-debugging-pipe (fds 3 and 4)."""

    def __init__(self, browser: Path, profile: Path, tmp: Path):
        # Sandbox rules match real paths, and the system temp folder sits behind a /var symlink.
        tmp, profile = tmp.resolve(), profile.resolve().parent.resolve() / profile.name
        to_chrome_r, self._to_chrome = os.pipe()
        self._from_chrome, from_chrome_w = os.pipe()
        env = {"PATH": os.defpath, "HOME": str(tmp / "home"), "CFFIXED_USER_HOME": str(tmp / "home"),
               "TMPDIR": str(tmp), "MAC_CHROMIUM_TMPDIR": str(tmp)}
        (tmp / "home").mkdir(exist_ok=True)
        # Chrome reads commands on fd 3 and writes responses on fd 4. A shell exec does the fd
        # remapping because preexec_fn is unsafe in the threaded service process.
        command = [
            "/bin/sh", "-c", 'r=$1; w=$2; shift 2; exec "$@" 3<&"$r" 4>&"$w"', "sh",
            str(to_chrome_r), str(from_chrome_w),
            "/usr/bin/sandbox-exec", "-D", f"WORKSPACE={tmp}", "-p", _MACOS_RENDER_PROFILE,
            str(browser), "--headless=new", "--remote-debugging-pipe", f"--user-data-dir={profile}",
            # The outer sandbox-exec profile confines Chrome; its own sandbox cannot nest inside it.
            "--no-sandbox", "--use-mock-keychain", "--password-store=basic",
            "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync",
            "--disable-background-networking", "--disable-component-update", "--mute-audio",
            "--hide-scrollbars", "--force-color-profile=srgb", "--allow-file-access-from-files",
            f"--window-size={WIDTH},{HEIGHT}", "about:blank",
        ]

        self._log = open(tmp / "chrome.log", "wb")
        self.process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=self._log, stderr=self._log, env=env,
            start_new_session=True, pass_fds=(to_chrome_r, from_chrome_w),
        )
        os.close(to_chrome_r)
        os.close(from_chrome_w)
        self._buffer = b""
        self._next_id = 0
        self.session: str | None = None

    def send(self, method: str, params: dict | None = None, *, session: bool = True, checkpoint=lambda: None):
        self._next_id += 1
        message = {"id": self._next_id, "method": method, "params": params or {}}
        if session and self.session:
            message["sessionId"] = self.session
        os.write(self._to_chrome, json.dumps(message).encode() + b"\0")
        deadline = monotonic() + _COMMAND_SECONDS
        while True:
            while b"\0" in self._buffer:
                raw, self._buffer = self._buffer.split(b"\0", 1)
                reply = json.loads(raw)
                if reply.get("id") == self._next_id:
                    if "error" in reply:
                        raise RuntimeError(f"Chrome rejected {method}.")
                    return reply.get("result", {})
            checkpoint()
            if monotonic() > deadline or self.process.poll() is not None:
                raise RuntimeError(f"Chrome did not answer {method}.")
            ready, _, _ = select.select([self._from_chrome], [], [], 0.25)
            if ready:
                chunk = os.read(self._from_chrome, 1 << 20)
                if not chunk:
                    raise RuntimeError("Chrome closed the DevTools pipe.")
                self._buffer += chunk

    def close(self):
        for fd in (self._to_chrome, self._from_chrome):
            try:
                os.close(fd)
            except OSError:
                pass
        if self.process.poll() is None:
            stop_process_group(self.process)
        self._log.close()


def board_states(timeline: dict, lecture: dict) -> list[tuple[int, tuple]]:
    """Return (first_frame, state) for every frame where the visible board changes."""
    items = []
    for index, (segment, timing) in enumerate(zip(lecture["segments"], timeline["segments"], strict=True)):
        start, end = timing["startFrame"], timing["startFrame"] + timing["frames"]
        for item in segment["board"]:
            begin = start + int(item.get("at", 0))
            items.append((index, start, end, begin, max(1, int(item.get("dur", 1)))))
    changes, last = [], None
    for frame in range(timeline["totalFrames"]):
        state = tuple(
            round(min(1.0, (frame - begin + 1) / dur), 3) if start <= frame < end and frame >= begin else 0.0
            for _, start, end, begin, dur in items
        )
        if state != last:
            changes.append((frame, state))
            last = state
    return changes


_PAGE = """<!doctype html>
<html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<style>
html, body { margin: 0; width: 100%; height: 100%; overflow: hidden; background: #5a3a22; }
#frame { position: absolute; inset: 0; padding: 18px; box-sizing: border-box;
  background: linear-gradient(135deg, #7a5133, #5a3a22 45%, #6b4529); }
#board { position: relative; width: 100%; height: 100%; border-radius: 6px; overflow: hidden;
  box-shadow: inset 0 0 60px rgba(0,0,0,.55);
  background: radial-gradient(ellipse at 35% 30%, #3f5a4c 0%, #2e4339 55%, #24362e 100%); }
svg { position: absolute; inset: 0; width: 100%; height: 100%; }
.chalk { font-family: "Chalkboard SE", "Chalkboard", "Marker Felt", "Comic Sans MS", sans-serif;
  line-height: 1.18; color: #f1efe6; text-shadow: 0 0 1px rgba(255,255,255,.55), 0 0 6px rgba(255,255,255,.08);
  overflow-wrap: anywhere; white-space: pre-wrap; }
.yellow { color: #f2d27a; } .white { color: #f1efe6; }
.xs { font-size: 34px; } .s { font-size: 42px; } .m { font-size: 46px; } .l { font-size: 70px; }
line, rect { stroke: #ebe8dc; stroke-width: 4; fill: none; stroke-linecap: round; stroke-linejoin: round; }
.lifeline { stroke: #a4b3a9; stroke-dasharray: 8 10; stroke-width: 2; }
.message { stroke: #f2d27a; }
</style></head>
<body><div id="frame"><div id="board"><svg id="svg" viewBox="0 0 1920 1080" preserveAspectRatio="none">
<defs><marker id="head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
<path d="M0,0 L10,5 L0,10" fill="none" stroke="#ebe8dc" stroke-width="1.6"/></marker></defs>
</svg></div></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const data = JSON.parse(document.getElementById('data').textContent);
const svg = document.getElementById('svg');
const NS = 'http://www.w3.org/2000/svg';
const nodes = [];
data.segments.forEach((segment, index) => {
  for (const item of segment.board) {
    let node;
    if (item.chalk !== undefined) {
      node = document.createElementNS(NS, 'foreignObject');
      node.setAttribute('x', item.x); node.setAttribute('y', item.y);
      node.setAttribute('width', item.width); node.setAttribute('height', 1080 - item.y);
      const div = document.createElement('div');
      div.className = `chalk ${item.size || 'm'} ${item.color === 'yellow' ? 'yellow' : 'white'}`;
      div.textContent = item.chalk;
      node.appendChild(div);
    } else if (item.stroke === 'box') {
      const [x, y, w, h] = item.points;
      node = document.createElementNS(NS, 'rect');
      Object.entries({ x, y, width: w, height: h, rx: 6, pathLength: 1 }).forEach(([k, v]) => node.setAttribute(k, v));
    } else if (item.stroke === 'arrow' || item.stroke === 'line') {
      const [x1, y1, x2, y2] = item.points;
      node = document.createElementNS(NS, 'line');
      Object.entries({ x1, y1, x2, y2 }).forEach(([k, v]) => node.setAttribute(k, v));
      if (item.stroke === 'arrow') {
        node.setAttribute('marker-end', 'url(#head)');
        if (item.color === 'yellow') node.setAttribute('class', 'message');
      } else node.setAttribute('class', 'lifeline');
    } else continue;
    node.style.display = 'none';
    svg.appendChild(node);
    nodes.push({ node, item, segment: index, text: item.chalk !== undefined });
  }
});
function drawState(state) {
  state.forEach((progress, i) => {
    const { node, item, text } = nodes[i];
    node.style.display = progress > 0 ? '' : 'none';
    if (progress <= 0) return;
    if (text) node.style.clipPath = progress >= 1 ? '' : `inset(0 ${(1 - progress) * 100}% 0 0)`;
    else if (item.stroke === 'arrow') {
      const [x1, y1, x2, y2] = item.points;
      node.setAttribute('x2', x1 + (x2 - x1) * progress);
      node.setAttribute('y2', y1 + (y2 - y1) * progress);
    } else if (item.stroke === 'box') {
      node.style.strokeDasharray = '1';
      node.style.strokeDashoffset = String(1 - progress);
    }
  });
}
window.renderState = (state) => {
  drawState(state);
  return new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))));
};
// CA-703: shrink any text that would run out of its box, into an arrow or into the next row.
// Only items of the same scene can share the board, so each scene is measured on its own.
function spanOf(item) {
  if (item.stroke === 'box') return [item.points[0], item.points[0] + item.points[2]];
  if (item.stroke === 'arrow') return [Math.min(item.points[0], item.points[2]), Math.max(item.points[0], item.points[2])];
  if (item.stroke === 'line') return [item.points[0], item.points[2]];
  return [item.x, item.x + item.width];
}
function topOf(item) {
  if (item.stroke === 'box') return item.points[1];
  if (item.stroke === 'arrow') return Math.min(item.points[1], item.points[3]) - 8;
  if (item.stroke === 'line') return Math.min(item.points[1], item.points[3]);
  return item.y;
}
function fitScene(mine) {
  mine.forEach(n => { n.node.style.display = ''; });
  for (const n of mine) {
    if (!n.text) continue;
    const item = n.item;
    const box = mine.find(o => o.item.stroke === 'box' && item.x >= o.item.points[0] && item.y >= o.item.points[1]
      && item.x < o.item.points[0] + o.item.points[2] && item.y < o.item.points[1] + o.item.points[3]);
    let limit;
    if (box) limit = box.item.points[1] + box.item.points[3] - 4 - item.y;
    else {
      let next = 1060;
      for (const o of mine) {
        if (o === n) continue;
        const [a, b] = spanOf(o.item);
        const edge = topOf(o.item) - 6;
        if (edge > item.y + 4 && a < item.x + item.width && b > item.x) next = Math.min(next, edge);
      }
      limit = next - item.y;
    }
    const div = n.node.firstChild;
    const base = parseFloat(getComputedStyle(div).fontSize);
    let size = base;
    // Prefer one line, slightly smaller, over an awkward wrap; wrap only when that is not enough.
    div.style.whiteSpace = 'nowrap';
    while (size > base * 0.7 && div.scrollWidth > item.width + 1) {
      size -= 1;
      div.style.fontSize = size + 'px';
    }
    if (div.scrollWidth > item.width + 1) {
      size = base;
      div.style.fontSize = '';
      div.style.whiteSpace = '';
    }
    while (size > base * 0.5 && (div.scrollHeight > limit || div.scrollWidth > item.width + 1)) {
      size -= 1;
      div.style.fontSize = size + 'px';
    }
    n.node.setAttribute('height', Math.max(limit, div.scrollHeight));
  }
  mine.forEach(n => { n.node.style.display = 'none'; });
}
window.boardReady = document.fonts.ready.then(() => {
  data.segments.forEach((_, s) => fitScene(nodes.filter(n => n.segment === s)));
  return nodes.length;
});
</script></body></html>
"""


def board_page(lecture: dict) -> str:
    data = json.dumps({"segments": [{"board": segment["board"]} for segment in lecture["segments"]]})
    return _PAGE.replace("__DATA__", data.replace("</", "<\\/"))


class FrameRenderer:
    """Renders workspace/lesson.mp4 from lecture.json, timeline.json and narration.wav."""

    name = "chrome-screenshots+ffmpeg"
    reports_progress = True  # CA-707: render() accepts fraction=

    def __init__(self, browser: Path):
        self.browser = browser.resolve()

    def render(self, workspace: Path, checkpoint, fraction=lambda done: None):
        if sys.platform != "darwin":
            raise RuntimeError("Render isolation requires macOS.")
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg or not self.browser.is_file():
            raise RuntimeError("Install FFmpeg and a local Chrome or Chromium executable.")
        lecture = json.loads((workspace / "lecture.json").read_text(encoding="utf-8"))
        timeline = json.loads((workspace / "timeline.json").read_text(encoding="utf-8"))
        fps, total = int(timeline["fps"]), int(timeline["totalFrames"])
        changes = board_states(timeline, lecture)

        # Chrome's profile holds sockets and links, so it lives outside the checked workspace.
        with tempfile.TemporaryDirectory(prefix="cunyanimate-frames-") as scratch:
            tmp = Path(scratch).resolve()
            page = tmp / "board.html"
            page.write_text(board_page(lecture), encoding="utf-8")
            chrome = ChromePipe(self.browser, tmp / "profile", tmp)
            encoder = None
            try:
                target = next(t for t in chrome.send("Target.getTargets", session=False,
                                                     checkpoint=checkpoint)["targetInfos"] if t["type"] == "page")
                chrome.session = chrome.send("Target.attachToTarget", {"targetId": target["targetId"], "flatten": True},
                                             session=False, checkpoint=checkpoint)["sessionId"]
                chrome.send("Emulation.setDeviceMetricsOverride",
                            {"width": WIDTH, "height": HEIGHT, "deviceScaleFactor": 1, "mobile": False}, checkpoint=checkpoint)
                chrome.send("Page.navigate", {"url": page.as_uri()}, checkpoint=checkpoint)
                for _ in range(80):
                    ready = chrome.send("Runtime.evaluate", {"expression": "window.boardReady", "awaitPromise": True,
                                                             "returnByValue": True}, checkpoint=checkpoint)
                    if ready.get("result", {}).get("type") == "number":
                        break
                    checkpoint()
                else:
                    raise RuntimeError("The board page did not load.")

                encoder = subprocess.Popen(
                    [ffmpeg, "-nostdin", "-y", "-v", "error", "-protocol_whitelist", "file,pipe",
                     "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg", "-i", "pipe:0",
                     "-i", str(workspace / "narration.wav"),
                     "-map", "0:v", "-map", "1:a", "-frames:v", str(total),
                     "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-pix_fmt", "yuv420p",
                     "-r", str(fps), "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
                     str(workspace / "lesson.mp4")],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=open(tmp / "ffmpeg.log", "wb"),
                    start_new_session=True,
                )
                boundaries = [frame for frame, _ in changes] + [total]
                for shot_index, ((first, state), following) in enumerate(zip(changes, boundaries[1:])):
                    checkpoint()
                    # Screenshots are most of the work; encoding the rest is the last 10%.
                    fraction(0.9 * shot_index / len(changes))
                    chrome.send("Runtime.evaluate", {"expression": f"window.renderState({json.dumps(state)})",
                                                     "awaitPromise": True}, checkpoint=checkpoint)
                    shot = chrome.send("Page.captureScreenshot", {"format": "jpeg", "quality": JPEG_QUALITY,
                                                                  "optimizeForSpeed": True}, checkpoint=checkpoint)
                    image = base64.b64decode(shot["data"])
                    for _ in range(following - first):
                        encoder.stdin.write(image)
                encoder.stdin.close()
                deadline = monotonic() + 600
                while encoder.poll() is None:
                    checkpoint()
                    if monotonic() > deadline:
                        raise RuntimeError("FFmpeg did not finish encoding.")
                    try:
                        encoder.wait(timeout=0.25)
                    except subprocess.TimeoutExpired:
                        pass
                if encoder.returncode:
                    raise RuntimeError("FFmpeg could not encode the lesson.")
                fraction(1.0)
            finally:
                if encoder and encoder.poll() is None:
                    stop_process_group(encoder)
                chrome.close()
