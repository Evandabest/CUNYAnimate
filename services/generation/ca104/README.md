# CA-104 audio-timed lecture render

The synthetic lesson demonstrates a stack push and pop. The [storyboard](fixtures/storyboard.json) has one narration line per scene and cites page 1 of the [fixture source](fixtures/source.md). The MP3 fixtures were generated with the macOS Samantha voice at 24 kHz mono.

## Run the local fixture

Use Python 3.10+, Node 22.12+ on the Node 22 line, npm, FFmpeg with ffprobe, Git, and a local Chrome or Chromium executable. The prototype uses the POSIX render process group API. The commands below use macOS Chrome.

From the CUNYAnimate root, prepare the toolkit once in a writable directory.

```sh
toolkit="$(mktemp -d)/agent-video-toolkit"
git clone https://github.com/digitalsamba/agent-video-toolkit.git "$toolkit"
git -C "$toolkit" checkout --detach 8938de198bd1c733e7db840b473dbf1078ff33c2
npm --prefix "$toolkit/templates/lecture" ci
```

Run the same command twice for independent workspaces.

```sh
python3 services/generation/ca104/render.py "$toolkit" \
  --browser "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
```

The runner stages `templates/lecture` and its shared library under a fresh temporary directory. It uses the upstream lockfile (Remotion 4.0.547, React 18, and the matching CLI and renderer packages) and substitutes system fonts in the staged copy to keep the render offline. The chalkboard works without Blender. Initial setup downloads the toolkit and npm packages. Rendering uses the local browser, loopback asset serving, and local encoding.

Read the reported workspace for `projects/stack/out/lecture.mp4`, `projects/stack/timeline.json`, `lesson.vtt`, and `render.log`. The runner calls the toolkit's Python timeline command and the template's `npm run render` command at half scale (960 × 540) with concurrency 2. It decodes the finished MP4 with FFmpeg before reporting success. Ctrl-C stops the render process group. A render that exceeds 180 seconds is also stopped. Logs and any partial workspace files are retained for inspection.

## Timing and handoff

The template reads `public/audio/scenes/<id>.mp3` and `<id>.captions.json` for each scene. The toolkit measures the finished MP3 clips with ffprobe and writes the start frame, duration, and any word frames to `timeline.json`. The second board scene starts at the first clip's end rounded to the nearest frame. The template animates the previous board's wipe into that boundary and draws the next board from its start frame.

The fixture provides a scene-level WebVTT sidecar. Its cue starts use the same frame positions as playback, and the text comes from the storyboard. Word-level fixture timings are empty. For CA-204 and CA-304, carry the scene ID, narration, source reference, clip path and measured duration alongside any scene-relative word offsets. The toolkit consumes word offsets for named visual cues after converting them to timeline frames.

## Optional Azure Speech smoke

Install the [Azure Speech Python SDK](https://learn.microsoft.com/azure/ai-services/speech-service/how-to-speech-synthesis?pivots=programming-language-python) into a virtual environment and provide `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION` in that shell. The default voice is `en-US-JennyNeural`. Set `AZURE_SPEECH_VOICE` to choose another voice.

```sh
python -m pip install azure-cognitiveservices-speech
python services/generation/ca104/render.py "$toolkit" --azure \
  --browser "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
```

This mode sends the two synthetic narration lines to Azure. It keeps the 24 kHz 16-bit PCM WAV files and a `*.word-boundaries.json` file per scene with the WAV duration and scene-relative word offsets in milliseconds, then feeds MP3 conversions to the same toolkit renderer. Compare a reported word offset against its WAV before using that timing in a later adapter. Live synthesis, word-offset playback comparison, and Azure cost are pending because Speech credentials were unavailable during the spike.

## Verification results

Two clean workspaces on macOS arm64 produced decodable H.264/AAC MP4s at 960 × 540, 30 fps, 167 frames, and 5.568 seconds. The runs used Python 3.12.10, Node 22.23.2, npm 10.9.8, FFmpeg 8.1.1, and Chrome 158.0.8127.108.

| Run | Render | Total wall time | Maximum RSS reported by `time -l` | MP4 size |
| --- | ---: | ---: | ---: | ---: |
| 1 | 21.88 s | 22.32 s | 1.48 GiB | 340,446 bytes |
| 2 | 21.54 s | 21.89 s | 1.36 GiB | 340,055 bytes |

The clips measured 1.484 s and 3.076 s. The second scene starts on frame 45 at 1.500 s, within one frame of the first clip's measured end. Matching the fixture waveforms against the first MP4 located the narration starts at 0.000 s and 1.500 s. Sampled frames showed A on the first board, a cleared board at the boundary, and the empty stack on the second board. Decoded frames 15 and 54 matched across both runs, and the WebVTT sidecars matched.

Interrupting a third run during frame rendering returned exit code 130. The runner retained the log, timeline, and caption sidecar and left no finished MP4 or live render process group.

The fixture used zero metered generation calls and incurred $0 in provider charges. Local compute and electricity were outside the cost measurement.
