# CA-304 storyboard renderer

The worker turns a frozen CA-204 storyboard into a staged MP4, WebVTT captions, and a source manifest. The stack fixture traces an empty stack through a push and a pop using the CA-204 synthetic source.

## Local fixture

Use Python 3.10+, Git, Node 22.12+ on the Node 22 line, npm, FFmpeg, and a local Chrome or Chromium executable. The renderer uses POSIX process groups. Run from the repository root.

```sh
python3 -m pip install -r services/generation/ca204/requirements.txt

toolkit="$(mktemp -d)/agent-video-toolkit"
git clone https://github.com/digitalsamba/agent-video-toolkit.git "$toolkit"
git -C "$toolkit" checkout --detach 8938de198bd1c733e7db840b473dbf1078ff33c2
npm --prefix "$toolkit/templates/lecture" ci

browser="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
work="$(mktemp -d)"
python3 -m services.generation.ca304 "$toolkit" --browser "$browser" --work-dir "$work"
python3 -m pytest -q services/generation
```

The fixture uses two prerecorded 24 kHz mono PCM clips recorded with the macOS Samantha voice for the exact CA-204 narration. The run prints the path to `source-manifest.json`. Resolve artifact paths relative to that file. Remotion 4.0.547 and React 18 come from the toolkit template lockfile. The staged template uses local fonts and chalkboard assets. Setup downloads the toolkit and npm packages. Rendering uses the local browser, loopback asset serving, and local encoding.

## Worker handoff

Call `render_storyboard(frozen, work_dir, voice, renderer, progress=…, cancelled=…)` from `services.generation.ca304.worker`. Pass a `FrozenStoryboard` or its serialized v1 object, an existing private work directory, a voice adapter, and a `ToolkitRenderer`. Progress callbacks receive `synthesizing`, `timing`, and `rendering`. The cancellation callback returns a boolean. Each attempt has its own directory and stages its output only after a successful render and MP4 decode. Cancellation raises `RenderCancelled` and terminates the render process group. Failed attempts are removed.

The source manifest ties the script revision, scene and cue IDs, audio paths, and measured offsets to the cited document revisions and pages. It points to the frozen storyboard, toolkit input, timeline, narration WAV, caption sidecar, and MP4. Pass the manifest to the caller for publication. Revalidating and freezing an edit produces a new revision, and each render synthesizes its own audio.

The recorded sample count determines scene and caption timing. Usable Azure word events time the narration cues. When events are unavailable, the worker measures separate cue clips and joins them into the scene WAV. It concatenates the scene audio without added pauses for the toolkit narration track. The composition uses one cumulative sample clock at 30 fps, rounding internal boundaries to the nearest frame and rounding up the final frame count. WebVTT uses the sample clock at millisecond resolution.

## Azure Speech smoke

Install the Microsoft Speech SDK into the same virtual environment as the planner dependencies. Set `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION` in the shell. The default voice is `en-US-JennyNeural`. Set `AZURE_SPEECH_VOICE` to override it.

```sh
python3 -m pip install azure-cognitiveservices-speech
python3 -m services.generation.ca304 "$toolkit" \
  --browser "$browser" --work-dir "$work" --azure
```

The command sends the synthetic narration text to Azure. To render another frozen CA-204 script, pass its JSON with `--storyboard`. For the live smoke record the voice from the source manifest, clip durations and alignment methods from `timeline.json`, and usage from the Azure resource's metrics. Keep credentials out of logs and review evidence. The live run and provider usage are pending because Azure Speech credentials were unavailable.

## Local performance and verification

The baseline used macOS arm64, Python 3.12.10, Node 22.23.2, npm 10.9.8, Chrome 158.0.8127.108, and FFmpeg 8.1.1.

| Measure | Fixture result |
| --- | --- |
| Toolkit render, MP4 decode, and staging | 27.70 s |
| Worker wall time through final manifest preparation | 27.71 s |
| Video | H.264, 960 × 540, 30 fps, 203 frames |
| Audio and container | AAC, 6.784 s MP4, 326,805 bytes |
| Narration | 6.747 s, 161,933 samples |
| Second scene | PCM offset 3.183208 s, WebVTT 3.183 s, video frame 95 |
| Provider requests | 0 |

The MP4 decoded and played through in FFplay on macOS. Sampled frames showed the push changing Empty to A and the pop changing A to Empty, alongside the worked step `[A] → []`. The second board cleared at frame 95 and the pop drawing appeared on frame 96, within one frame of the cue boundary. Waveform comparison placed both decoded narration clips at their original sample offsets. The manifest resolved both scenes to page 1 of the synthetic notes at revision `fixture-v1`.

The generation suite passed 45 tests, including the 2.0 and 3.5 second timing case, a shifted first clip, simulated word events and cue fallback, delayed synthesis failure, cancellation, and a non-zero renderer exit. Interrupting a second toolkit run during frame rendering returned exit 130 and left an empty work directory.
