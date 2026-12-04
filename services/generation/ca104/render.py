"""Render the CA-104 synthetic storyboard using the pinned toolkit lecture template."""

import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

FIXTURES = Path(__file__).resolve().parent / "fixtures"
REVISION = "8938de198bd1c733e7db840b473dbf1078ff33c2"


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def timecode(seconds):
    hours, remainder = divmod(round(seconds * 1000), 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, milliseconds = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{milliseconds:03}"


def use_system_fonts(library):
    # Keep the staged upstream template offline. Both imports otherwise fetch Google Fonts.
    for filename, font, name, fallback in [
        ("Lecture.tsx", "Inter", "SANS", "Arial"),
        ("chalk.tsx", "Kalam", "HAND", "Verdana"),
    ]:
        path = library / "lecture" / filename
        source = path.read_text(encoding="utf-8")
        source = source.replace(f"import {{ loadFont }} from '@remotion/google-fonts/{font}';\n", "")
        lines = source.splitlines()
        declaration = next(line for line in lines if line.startswith(f"export const {{ fontFamily: {name} }}"))
        source = source.replace(declaration, f"export const {name} = '{fallback}, sans-serif';")
        path.write_text(source, encoding="utf-8")


def run_render(command, project, log):
    started = time.monotonic()
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            command, cwd=project, stdout=output, stderr=subprocess.STDOUT, start_new_session=True
        )
        try:
            if process.wait(timeout=180):
                raise RuntimeError(f"Toolkit render failed. See {log}")
        except (KeyboardInterrupt, subprocess.TimeoutExpired):
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            raise
    return time.monotonic() - started


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("toolkit", type=Path)
    parser.add_argument("--browser", type=Path, required=True, help="Local Chrome or Chromium executable")
    parser.add_argument("--azure", action="store_true", help="Synthesize the synthetic narration with Azure")
    args = parser.parse_args()
    toolkit = args.toolkit.resolve()
    browser = args.browser.resolve()
    if not browser.is_file():
        parser.error("Provide an installed Chrome or Chromium executable.")
    revision = subprocess.check_output(["git", "-C", toolkit, "rev-parse", "HEAD"], text=True).strip()
    if revision != REVISION:
        parser.error(f"Expected toolkit commit {REVISION}.")
    template = toolkit / "templates" / "lecture"
    if not (template / "node_modules" / ".bin" / "remotion").is_file():
        parser.error("Run npm ci in the pinned toolkit's templates/lecture directory first.")

    if args.azure:
        from speech import make_synthesizer

        synthesize = make_synthesizer()

    workspace = Path(tempfile.mkdtemp(prefix="cunyanimate-ca104-"))
    print(f"Workspace: {workspace}", flush=True)
    project = workspace / "projects" / "stack"
    shutil.copytree(template, project, ignore=shutil.ignore_patterns("node_modules", "out", "cast", "blender"))
    shutil.copytree(toolkit / "lib", workspace / "lib")
    use_system_fonts(workspace / "lib")
    (project / "node_modules").symlink_to(template / "node_modules", target_is_directory=True)
    (project / "timeline.json").unlink()
    audio = project / "public" / "audio" / "scenes"
    shutil.rmtree(audio)
    audio.mkdir()
    storyboard = json.loads((FIXTURES / "storyboard.json").read_text(encoding="utf-8"))
    write_json(project / "lecture.json", storyboard)
    for segment in storyboard["segments"]:
        scene_id = segment["id"]
        mp3 = audio / f"{scene_id}.mp3"
        if args.azure:
            wav = workspace / f"{scene_id}.wav"
            speech = synthesize(segment["narration"], wav)
            subprocess.run(["ffmpeg", "-v", "error", "-i", wav, "-c:a", "libmp3lame", mp3], check=True)
            write_json(workspace / f"{scene_id}.word-boundaries.json", speech)
            offsets = speech["words"]
        else:
            shutil.copyfile(FIXTURES / mp3.name, mp3)
            offsets = []
        write_json(audio / f"{scene_id}.captions.json", offsets)

    subprocess.run([sys.executable, toolkit / "tools" / "lecture.py", "timeline", project], check=True)
    timeline = json.loads((project / "timeline.json").read_text(encoding="utf-8"))
    fps = timeline["fps"]
    cues = ["WEBVTT", ""]
    for index, (segment, timing) in enumerate(zip(storyboard["segments"], timeline["segments"], strict=True)):
        start = timing["startFrame"] / fps
        end = start + timing["dur"]
        if index + 1 < len(timeline["segments"]):
            end = min(end, timeline["segments"][index + 1]["startFrame"] / fps)
        cues.extend([f"{timecode(start)} --> {timecode(end)}", segment["narration"], ""])
    (workspace / "lesson.vtt").write_text("\n".join(cues) + "\n", encoding="utf-8")

    log = workspace / "render.log"
    try:
        elapsed = run_render(
            ["npm", "run", "render", "--", f"--browser-executable={browser}", "--concurrency=2", "--scale=0.5"],
            project,
            log,
        )
    except (KeyboardInterrupt, subprocess.TimeoutExpired) as error:
        print(f"Render interrupted. Partial files and log are in {workspace}", file=sys.stderr)
        raise SystemExit(130 if isinstance(error, KeyboardInterrupt) else 124) from None
    output = project / "out" / "lecture.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", output, "-f", "null", "-"], check=True)
    print(f"Decoded {output} successfully. Render took {elapsed:.2f} s. Log: {log}")


if __name__ == "__main__":
    main()
