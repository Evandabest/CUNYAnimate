# CA-604 lesson quality review

The packaged-candidate review is pending the qualified installer and its checksum, the approved provider configuration, and the pilot protocol. The reference batch uses synthetic material prepared for CA-604. The CA-504 benchmark remains the comparison baseline. Paid-cost measurement is waived for the hackathon-provided API key.

## Synthetic reference batch

Generate the four-page reference PDF from the repository root with the Python environment used for the Flask tests. Load it into the approved pilot test course and use a fresh app profile. Match the approved text and physical pages in the preview to the case before submitting. Record any missing page before approving the preview.

```sh
review_dir=$(mktemp -d)
python - "$review_dir/ca-604-reference.pdf" <<'PY'
from pathlib import Path
import sys

from services.api.tests.pdf_factory import make_pdf

pages = [
    "A queue serves items in arrival order: first in, first out.",
    "Red joins before Blue. Serving the front removes Red and leaves Blue.",
    "The mean of 3, 5, and 10 is (3 + 5 + 10) / 3 = 18 / 3 = 6.",
    "A counter starts at zero. On each clap, add one. After two claps it shows two.",
]
Path(sys.argv[1]).write_bytes(make_pdf(pages))
PY
```

| Case | Question to submit | Expected source and playback |
| --- | --- | --- |
| Queue across pages | What rule decides who leaves a queue first, and what happens when Red joins before Blue and the front is served? | Page 1 supports FIFO. Page 2 supports the trace. Show Red in front, remove Red, and leave Blue in the queue. |
| Mean worked example | How do you find the mean of 3, 5, and 10? Show why the divisor is three. | Page 3 supports the sum, divisor and result. Show that there are three values, add them to get 18, and divide by three to get 6. |
| Counter cue | Show a counter at zero and animate both increments as you narrate the first and second claps. | Page 4 supports both increments and the final count. Show the visible `0 → 1 → 2` changes with the matching spoken steps and captions. |

## Attempt and playback records

Record the candidate SHA and installer SHA-256, OS build and hardware, renderer and speech versions, OpenAI model, speech provider and voice, and approval reference. Use a separate report for each candidate and provider configuration. Keep the approved source revision and the published video ID with each reviewed case.

| Case | Submission ID | Attempt ID and number | Outcome and video ID | Stage times (s) | Failure category and synthetic reproduction |
| --- | --- | --- | --- | --- | --- |
|  |  |  |  |  |  |

Play every completed video with captions in the installed app. Score each check as pass or fail after review. Record a missing measurement as pending. For each failure, record the time or scene, expected result, observed result and steps to reproduce with the synthetic PDF.

| Case and video ID | Citation support | Correctness | Legibility | Caption and visual cue alignment | Visual usefulness and worked example | Evidence and reproduction |
| --- | --- | --- | --- | --- | --- | --- |
|  |  |  |  |  |  |  |

- Verify each material claim against the cited revision and physical page. For the queue, verify the rule and trace against their respective pages.
- Check notation, values, and state changes. Review legibility at the app’s default playback size and judge whether the visuals explain the operation. For the mean, confirm the transition from sum to division is shown.
- At the first and second claps, record the spoken cue and visible change times alongside the WebVTT times. Check caption text against the audio. Look for cutoffs, overlap and drift. Compare the final scene and last caption end with the measured media duration and the end of the narration. The Wave 05 local comparison allows up to two video frames of visual cue offset.
- Calibrate reviewers with a known-good cue and a synthetic change. For the queue, cite page 3 for FIFO and expect a citation failure. For the counter, move the second caption and visual change 300 ms after its spoken cue at 30 fps and expect a cue-alignment failure. Ask the reviewer to record the reason for each score.

## Release comparison

| Measure | Wave 05 comparison or decision criterion | Packaged result |
| --- | --- | --- |
| Citation support and cue sync | Zero unapproved citations or out-of-sync cues | Pending |
| Lesson quality | Every reviewed lesson passes the rubric | Pending |
| Failed and retried attempts | Report their counts and categories | Pending |
| Local rendering | Report separately. Wave 05 provisional p95 is 32 s for its local corpus on comparable hardware. | Pending |

Use the reviewed video count and attempt count in the joint readout. Include redacted evidence and synthetic reproductions for any issue that would require a corrective candidate or a narrower lesson scope.

## Local review controls

On source `e324954ca1916ef3fbc28ac1e32364c5af7ba14e` with macOS 27.2 arm64 and local macOS Samantha speech, the [CA-504 rectangle fixture](../wave-05-release-candidate/CA-504-BENCHMARK.md#run-the-benchmark) completed in 29.848 s through worker staging, including 26.559 s of toolkit rendering. The one completed control consumed $0 in provider spend. A separate run inside the agent sandbox failed during synthesis because the narration WAV was empty or truncated. That run made zero provider calls. The repeat outside the agent sandbox completed. These controls use worker output and the existing CA-504 fixture.

Both scenes cited the approved page 2. The frames showed the formula and `4 × 3 = 12 square units` with legible dimension labels. The dimensions appeared as labeled boxes without a drawn rectangle. The second caption started at 4.133 s, the board cleared at frame 124 (4.133 s), and the substituted equation appeared at frame 125 (4.167 s). Both decoded audio segments aligned at zero sample shift. Narration and the final caption ended at 7.190 s, the video track ended at 7.200 s, and the container ended at 7.211 s.

The automated reference check passed on the original output. In copies of the control artifacts, changing the resolved source page from 2 to 1 flagged both scenes, and changing the second caption start from 4.133 s to 4.433 s flagged the timing mismatch. To reproduce, render `--case rectangle --repeat 1` with the CA-504 command, then pass each changed copy to `services.generation.ca504.review.reference_checks` with `evidence_for("rectangle")`. The separately prepared CA-604 reference PDF extracted as four pages in the expected order. The three pilot cases and independent reviewer calibration are pending on the qualified candidate.
