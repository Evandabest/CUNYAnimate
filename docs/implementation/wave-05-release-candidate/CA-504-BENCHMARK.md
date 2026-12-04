# CA-504 pilot benchmark

The benchmark starts when a synthetic approved snapshot is submitted to the planner. The timer stops when CA-304 has staged the MP4 and WebVTT after probing and fully decoding the audio and video tracks. The worker benchmark runs serially with a private workspace per attempt. The packaged candidate check also measures queueing, library publication and time to playback in the desktop.

## Wave 04 baseline

Run on December 4, 2026 from main `6e74541486b0dd1e921da356f3cbc9d5d5e702c2`. The app, services, and shared packages match the verified Wave 04 commit `0280791d05e60e5bc25ef420d2abb16aae5907c7`. The machine was a MacBook Pro (`Mac15,6`, Apple M3 Pro, 18 GiB) running macOS 27.2 build `26B123` on arm64. This is the measured development host. Confirm the actual pilot machine in CA-501.

| Component | Local configuration |
| --- | --- |
| Planning | Frozen fixture planner, Python 3.12.10, six scenes, 1,800 narration characters and a 4,096-token provider output budget |
| Speech | macOS Samantha, 24 kHz mono PCM, measured cue clips |
| Rendering | Toolkit `8938de198bd1c733e7db840b473dbf1078ff33c2`, Remotion 4.0.547, Node v22.23.2, Chrome 158.0.8127.108, FFmpeg 8.1.1, 960 × 540 at 30 fps, two render slots, bundle cache disabled |
| Limits | 256 MiB per attempt, 120 s synthesis, 180 s render, 60 s validation, one benchmark submission in flight |
| Service settings for the candidate comparison | Wave 04 defaults allow two concurrent jobs, poll every 0.25 s, accept up to 25 MiB and 300 pages per PDF, and select up to five 600-character preview excerpts |

| First run, no retries | Outcome | Plan (s) | Speech (s) | Timing (s) | Render stage (s) | Validation (s) | Playable (s) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Stack 1 | Complete | 0.003 | 2.996 | 0.002 | 25.600 | 0.162 | 28.763 |
| Rectangle 1 | PermissionError | 0.002 | 2.783 | 0.002 | 26.436 | — | — |
| Stack 2 | PermissionError | 0.002 | 2.662 | 0.001 | 25.614 | — | — |
| Rectangle 2 | Complete | 0.002 | 2.748 | 0.001 | 26.334 | 0.159 | 29.245 |

The first run completed **2 of 4 submissions**. Playable latency was **28.763 s p50 and 29.245 s p95** (range 28.763–29.245 s, two samples). The two completed toolkit renders took 25.599 and 26.334 s. Both failures occurred during rendering and left their attempt directories empty. Provider usage and spend were zero across all four attempts, or **$0 per completed local fixture**.

Both completed MP4s played through FFplay. The stack video showed the top label and both state changes. It explained the one-item example, but it never says “last in, first out” or demonstrates the order with multiple items. Score that reference claim as missing. The rectangle showed both dimension labels, the formula, and the substitution without clipping or glyph loss. The labels appear in boxes without a geometric rectangle. Source revisions and pages passed the reference check for both outputs. The stack and rectangle second captions start at 3.183 s and 4.133 s. The board began changing at frames 95 and 124 and displayed the next scene by frames 96 and 125 respectively. The decoded audio matched the source narration with a best alignment of zero sample shift for all four scenes. The in-app caption overlay and the live voice still need playback review on the installed candidate.

The repeat run enabled one retry and completed **4 of 4 submissions on the first attempt**. Playable latency was **28.311 s p50 and 30.325 s p95** (range 28.218–30.325 s, four samples). Completed toolkit render time ranged from 25.346 to 27.374 s. All four reference checks passed. Across both runs, **6 of 8** submissions completed, with **28.763 s p50 and 30.325 s p95** and zero provider spend. The retry path and cost of failing attempts and retries were checked with a known data set in the tests. The rendering permission error remains unreproduced in the repeat run. The benchmark now records the source location of future failures in addition to their type and stage.

| Completed outputs | Citation support | Correctness | Legibility | Cue alignment | Worked example |
| --- | --- | --- | --- | --- | --- |
| Stack (3) | Pass | Fail, required LIFO claim omitted | Pass | Pass for the fixture sidecar and scene boundary | Pass for the specified one-item trace |
| Rectangle (3) | Pass | Pass | Pass | Pass for the fixture sidecar and scene boundary | Pass |

## Provisional targets

- **Local performance.** On comparable macOS arm64 hardware, aim for planner-to-playable p95 at or below 35 s and toolkit-render p95 at or below 32 s for this corpus. These bounds round up the highest observed times by about 15–17%. Revisit them with a larger pilot sample.
- **Completion and quality.** Require all four repeated submissions to complete, both lessons to pass the rubric, and zero unapproved citations or out-of-sync cues before accepting the candidate spot-check. The initial render errors and missing stack claim remain open.
- **Cost.** The local fixture cap is $0 in provider spend. For the paid pilot, provisionally cap total provider spend at 1.2 × measured all-attempt spend per completed video × planned number of completed pilot videos. The 20% reserve covers variance beyond the baseline, which already includes failed attempts and retries. Record the approved USD cap after the authorized live run. Paid pilot cost and end-to-end latency targets are pending an OpenAI run and a wired installer.

## Run the benchmark

Follow the [CA-304 setup](../../../services/generation/ca304/README.md) for the pinned toolkit, planner dependencies, Node, Chrome and FFmpeg. From the repo root on macOS, set `toolkit` and `browser` as in that setup, then run:

```sh
output="$(mktemp -d)/ca504"
python3 -m services.generation.ca504 run "$toolkit" --browser "$browser" --output "$output"
python3 -m services.generation.ca504 summarize "$output/report.json"
```

The default runs the stack and rectangle lessons twice each with local macOS Samantha speech. Use `--case stack` for the representative smoke check. Add `--retries 1` to retry each failed submission once. Retain the output directory for playback and the JSON report for the evidence record.

In the same Python environment, install the live benchmark dependencies. Set `OPENAI_API_KEY` and `OPENAI_MODEL` in the root `.env`. The default Microsoft voice is `en-US-JennyNeural`. Set `EDGE_TTS_VOICE` to use a different voice.

```sh
python3 -m pip install -r services/generation/ca504/requirements-live.txt
set -a
source .env
set +a
python3 -m services.generation.ca504 run "$toolkit" --browser "$browser" \
  --output "$(mktemp -d)/ca504-live" --live
```

Live mode sends the synthetic question and excerpts to OpenAI and sends the generated narration to Microsoft Edge Read Aloud through the third-party [edge-tts library](https://pypi.org/project/edge-tts/). The speech service needs an internet connection and works without a speech account or key. FFmpeg decodes the narration to 24 kHz mono PCM, the worker measures the cue clips, and the toolkit renders locally.

A separate smoke test used the fixed stack storyboard with `edge-tts` 7.4.2 and `en-US-JennyNeural`. It produced 7.848 s of narration and a validated MP4 and WebVTT. The citation and caption reference checks passed. This run used no OpenAI requests.

The report records OpenAI requests and available token usage, including cached input tokens when supplied. Microsoft speech request and submitted character counts include scene synthesis and any separate cue clips. Edge Read Aloud contributes $0 to provider spend. Timeouts or failed OpenAI requests can still incur charges. Use a dedicated measurement window and reconcile them with billing data or a documented estimate.

Pass a separate cost-evidence JSON file to `summarize` to include provider charges. Key each entry by the exact attempt ID from the report. For billing reconciliation, use billed usage where available and record the billing window or export reference. For an estimate, record the dated rates and calculation used. Enter zero for a provider only when evidence supports zero spend for the attempt.

```json
{
  "stack-1-attempt-1": {
    "openai_usd": "0.02",
    "speech_usd": "0",
    "kind": "estimate",
    "basis": "Example figures for illustrating the ledger shape"
  }
}
```

```sh
python3 -m services.generation.ca504 summarize "$output/report.json" --cost-evidence "$ledger"
```

Completion rate counts successful logical submissions divided by all submitted lessons. Latency percentiles use nearest rank over successful submissions and include elapsed time across retries. Each attempt has its own stage timings and outcome. Spend covers every billed attempt and cost per completed video divides that spend by the number of completed submissions. When known provider requests lack cost evidence, the cost figures remain open.

## Review the lesson

Use the [synthetic corpus](../../../services/generation/ca504/corpus.py) as the reference. Page numbers are one-based physical pages.

| Lesson | Source | What the playback should show |
| --- | --- | --- |
| Stack push and pop | `synthetic-stack-notes`, `fixture-v1`, p. 3 | Top is labeled. Push takes the stack from empty to A. Pop removes A from the top and returns to empty. The worked step shows `[A] → []`. |
| Rectangle area | `synthetic-rectangle-notes`, `fixture-v1`, p. 2 | Length 4 and width 3 are labeled. The rule is area = length × width. The example substitutes 4 and 3 and gets 12 square units. |

Open the MP4 and enable the adjacent `lesson.vtt` sidecar. With FFplay builds that have the subtitles filter, run the following from the manifest directory:

```sh
ffplay -autoexit -vf 'subtitles=lesson.vtt' lesson.mp4
```

Score each check as pass or fail for each output. Record playback timestamps and exact steps for failures.

| Check | Pass condition |
| --- | --- |
| Citation support | The source revision and physical page resolve to the reference and support every material claim made in each scene. |
| Correctness | The narrative, labels, state changes, equations, and units agree with the reference. |
| Visual legibility | Labels and expressions are visible at the normal playback size, with no clipping, lost glyphs or overlaps. |
| Cue alignment | The visual appears with the relevant narration, within two video frames on the local fixture. Captions match the spoken cue and do not cut off speech, overlap or drift. |
| Worked example | The lesson states the initial values or state, shows the operation and result, and explains how the result follows. |

The report's reference checks verify source page and revision against the approved snapshot and cue IDs and timing against the audio-derived manifest. Review the rendered pixels, caption text, and audio for the remaining checks. Record the case, attempt ID, failed check, timestamp, expected result, observed result, and enough steps to replay it.

## Packaged candidate and Wave 06 handoff

On the selected pilot hardware, record the installer SHA-256, commit, OS build, machine model, renderer and provider configuration. Use a fresh profile with the same synthetic lesson and capture submission through successful playback from the installed app. Check captions and source references in the installed player. Record any divergence from the worker baseline, including queueing, publication, media delivery, browser and toolkit versions, and render or provider settings. Give the report, reviewed samples and reproducible command to [CA-603](../wave-06-pilot/CA-603.md) and [CA-604](../wave-06-pilot/CA-604.md).

Repeat the live baseline when the OpenAI model or snapshot, speech provider, voice, client version or audio configuration, app limits, pilot hardware, or renderer settings change. Use the same corpus and compare results against the previous configuration.
