# CUNYAnimate Wave 06 post-merge test plan

Use this runbook to verify the merged desktop app, Brightspace client, Flask service, generation pipeline, and pilot tooling. Start with synthetic fixtures, then exercise authorized Brightspace access, then verify the installed course-to-video workflow when a candidate exists. Record the result of every applicable check so the next session can show exactly what works and where it stops.

| Source checkpoint | Commit |
| --- | --- |
| Merged `main` | `2af7b79ddc0f91776245ad0fe0e4dfbeac6dacc2` |
| Tested `integration/mvp` | `0f258125f3d1f6aad7a581d50b9d67f4878b37ee` |
| Previous `main` | `e324954ca1916ef3fbc28ac1e32364c5af7ba14e` |

The release PR records a **pre-pilot source checkpoint**. The merged tree matches the tested integration tree. The merge verification passed 417 Python tests, 18 contract fixtures, 14 desktop tests, 7 Brightspace tests, 13 Electron smoke scenarios, and the desktop-to-Flask synthetic job flow. Desktop typecheck and build also passed. A qualified installer, production worker wiring, live pilot, and installed playback are still open. [Wave 06 merge PR](https://github.com/Evandabest/CUNYAnimate/pull/33)

## 1. Prepare an isolated checkout

Use a graphical desktop for Electron and an environment that permits local loopback sockets. The desktop target uses Node 24.17.0 and npm 11.11.1. Python 3.12 is the Wave 05 baseline. For renderer checks, use macOS with FFmpeg, FFprobe, Chrome or Chromium, and the separate Node 22 toolchain required by the toolkit. Record OS build, architecture, and tool versions. On Windows use `services/api/.venv/Scripts/python.exe` in place of the POSIX Python path and translate shell commands as needed.

From the existing repository, create a separate Git checkout under a temporary directory. The CA-603 runner reads the Git commit from the checkout.

```sh
git fetch origin
wave06_root="$(mktemp -d)"
git clone --no-hardlinks --no-checkout . "$wave06_root/source"
cd "$wave06_root/source"
git switch --detach 2af7b79ddc0f91776245ad0fe0e4dfbeac6dacc2
git rev-parse HEAD
git diff --exit-code 0f258125f3d1f6aad7a581d50b9d67f4878b37ee HEAD

node --version
npm --version
python3 --version
npm ci
npm ci --prefix packages/contracts
python3 -m venv services/api/.venv
services/api/.venv/bin/python -m pip install \
  -r services/api/requirements-dev.txt \
  -r services/generation/ca204/requirements.txt
```

For synthetic work, start with a shell free of provider credentials and keep outputs in a private temporary directory. Use temporary fixture profiles and a disposable OS user or VM for destructive manual tests. A fresh Git checkout still shares normal Electron app data with other checkouts under the same OS user. [Desktop setup](../../../README.md) · [Local API setup](../../../services/api/README.md)

## 2. Run automated source verification

Run from the verified checkout root. Capture exit status and counts for each command. The exact counts below are the merge baseline and can change with the tested commit or available binaries.

```sh
unset OPENAI_API_KEY AZURE_SPEECH_KEY AZURE_SPEECH_REGION
npm run typecheck
npm run build
npm run test:sync --workspace @cunyanimate/desktop
npm test --workspace @cunyanimate/brightspace
npm run smoke
npm run sync:fixture --workspace @cunyanimate/desktop -- --desktop-jobs
services/api/.venv/bin/python -m pytest -q services/api/tests services/generation
(cd packages/contracts && node --import tsx check.ts)
```

| Check | Expected coverage and evidence |
| --- | --- |
| Typecheck and build | Successful exit. Electron main, preload and renderer bundles appear under `apps/desktop/dist`. |
| Desktop unit tests | 14 pass. Check Brightspace-to-Flask metadata, bounded credential use, PDF revision changes, logout races, scope rotation and stale result handling. |
| Brightspace client tests | 7 pass. Check session restore, enrollment pagination, PDF listing and downloads, denial, expiry, timeout and malformed or broken responses. |
| Electron smoke | 13 pass. Covers ready, empty, course error, document error, slow documents, expired session, denied source, unavailable source, submission error, empty preview, stale preview, connection and restore. |
| Desktop-to-Flask job fixture | Validates scoped sync, deduplication, replacement revisions, image-only rejection, physical page reference, approval, cancellation, retry, completion, stale approval and cache cleanup. Completion uses placeholder media. |
| Flask and generation | 417 pass with the merge-verification prerequisites. Record any deselected, skipped or blocked cases. Check the loopback restriction before classifying a socket permission error as an app failure. |
| Shared contracts | 18 fixtures pass, including rejection of invalid source, worker and job-state payloads. |

Run the CA-503 suite on both fresh and schema-3 synthetic profiles to verify upgrade behavior, repeat startup and handling of existing indexed materials. The full Python suite already includes the 13 CA-603 tests. [CA-503 check script](../../../scripts/check-ca503.sh) · [CA-603 check script](../../../scripts/check-ca603.sh)

```sh
bash scripts/check-ca503.sh
reliability_dir="$(mktemp -d)"
(
  cd services/api
  .venv/bin/python -m reliability run --output-dir "$reliability_dir"
  .venv/bin/python -m reliability validate "$reliability_dir/records.jsonl"
)
```

Expect 14 synthetic reliability rows, 10 successful cold-start and subsequent submissions, and 4 verified interruption recoveries. Check that interrupted runs have their own denominator and that p95 is unavailable at this sample size. The runner measures the fixture worker and uses synthetic mode. [CA-603 run format and thresholds](CA-603-PREP.md)

## 3. Follow the desktop and service flows on fixtures

Launch the fixture UI after building. Use the sample account and synthetic materials through this section.

```sh
npm start --workspace @cunyanimate/desktop -- --workspace-fixture=ready
```

| Check | Steps and expected outcome |
| --- | --- |
| Startup and navigation | Launch and connect the sample account. Select **Synthetic Automata**, toggle between **Entire course** and `lecture.pdf`, refresh course and material lists, and check that selection and loading states stay coherent. |
| Question input | Submit “How does a stack work?” by keyboard and by button. Check that blank or whitespace-only questions stay invalid and that input respects the 500-character limit after trimming. |
| Source review | Confirm that the preview refers to physical PDF page 3. Review the passage and approved scope before choosing **Approve sample sources**. In the loopback job fixture, confirm that the revision and physical page match the ingested bytes. That fixture uses its own page-2 PDF. |
| Workspace errors | Relaunch with the smoke scenario names from section 2 where exposed as workspace fixtures. For `denied` and `unavailable`, select `lecture.pdf` before submitting. Verify recoverable feedback and refresh or reconnect when offered. For `preview-stale`, the first approval should require a fresh review. |
| Account and scope lifecycle | Exercise canceled sign-in, restart and restore, expiry and reconnect, disconnect during a delayed request, and switching between synthetic accounts. Verify that the old account’s selected material, preview and in-flight responses cannot appear under the new scope. |
| File sync and search | Exercise initial indexing, an identical re-sync, a changed revision, and rejection of image-only, oversized or malformed input using the automated fixtures. Search within one authorized PDF and within the indexed course. Check that irrelevant sources and other scopes never appear in results. |
| Scoped requests | Check readiness on loopback. Use the Flask tests for authenticated routes to verify rejection of missing service credentials and revoked or mismatched account scope. Check that the service refuses non-loopback binding. |
| Preview approval | With the desktop-to-Flask fixture, change a revision or clear the cache before approval. Verify that stale approval fails and that a fresh preview can be approved. Only the displayed approved source revisions should reach the worker fixture. |
| Job lifecycle | Verify queued progress, cancel, retry, failure feedback and fixture completion. Check duplicate claim prevention, restart interruption, fresh approval when required, and prevention of late publication after cancel or scope revocation. |
| Library and cleanup | Use API regression tests to verify listing, metadata, scoped video and caption retrieval, restart persistence, deletion and removal of partial outputs. Verify that cache clearing removes indexed evidence, invalidates pending previews, cancels unfinished jobs, and preserves published videos until deleted. |
| Keyboard and layout | Tab through connect, course selection, material selection, question submission, preview and job actions. Check visible focus, loading and error announcements, legibility and scrolling at a narrow window size and enlarged display scale. Record caption accessibility separately on playable media. |

Use only temporary synthetic profiles for cache clearing, publishing and deletion checks. Keep the API route list and feature-specific verification results at hand. [Desktop fixture scenarios](../../../README.md#build-and-test) · [Local API routes](../../../services/api/README.md#routes) · [Wave 04 regression checks](../wave-04-end-to-end-mvp/SMOKE_TEST.md)

## 4. Render and inspect real media from synthetic inputs

Follow the CA-304 local fixture instructions to install the exact toolkit revision and run the frozen stack storyboard with prerecorded narration. Use the pinned toolkit's Node 22 environment for this stage. Then run the CA-504 stack and rectangle controls and inspect the CA-604 quality cases. The standalone renderer can produce playable media before the production Flask worker is connected. [CA-304 renderer fixture](../../../services/generation/ca304/README.md#local-fixture) · [CA-504 benchmark commands](../wave-05-release-candidate/CA-504-BENCHMARK.md#run-the-benchmark) · [CA-604 reference batch](CA-604-REVIEW.md)

| Check | Expected outcome |
| --- | --- |
| Grounding and storyboard | Planner uses only approved revisions and physical page citations. Unsupported claims are rejected or absent. Review the stack trace and the known stack-lesson correctness issue against the reference. Recheck revision identity after editing and freezing a storyboard. |
| Staged artifacts | The worker produces an MP4, WebVTT, narration and source manifest. Open the MP4 with a local player and use FFprobe to confirm decodable video and audio. Follow the source manifest to the original revision, page and cue. |
| Timing | Play from start to finish. Look for clipped narration, overlapping captions, cue drift and dead air. Compare visible changes against caption boundaries and decoded audio. Apply the documented two-frame comparison tolerance where applicable. |
| Lesson quality | Check the FIFO rule and trace on their separate pages, the mean calculation and divisor, and both counter increments with matching spoken and visible cues. Judge correctness, citation support, legibility and whether the visuals explain the worked example. Record time or scene for any defect. |
| Negative controls | Apply the CA-604 wrong-page and 300 ms caption-shift controls to copies. Verify that both are flagged. Use the worker regressions for timed-out stages, invalid media, canceled render and removal of unfinished artifacts. |
| Benchmark evidence | Save the report and capture logical submissions, attempt counts, failures, retries, completion rate and stage timing. Give standalone rendering and installed request-to-playable timing separate rows. Use the CA-504 32 s local render and 35 s planner-to-playable p95 targets only with comparable configurations and adequate samples. |

## 5. Ask the user to sign in for authorized Brightspace checks

Pause when the institution’s sign-in window opens and let the user enter their credentials and MFA directly. Have the user identify one authorized course and one permitted PDF. The sign-in window and local secret store are the places for authentication material. Keep passwords, MFA codes, cookies, provider keys, course excerpts and student identifiers out of chat, logs and shared reports. Any external speech or planner request also needs the approved provider configuration and affirmative consent for its input.

1. Build the source checkout and run the targeted live smoke. Supply the two approved numeric IDs via local shell variables. The command opens an isolated temporary profile and reports stage outcomes for sign-in, enrollment, single-PDF retrieval and tenant-link validation.

   ```sh
   npm run smoke:brightspace --workspace @cunyanimate/desktop -- \
     --course-id="${APPROVED_COURSE_ID}" --document-id="${APPROVED_TOPIC_ID}"
   ```

2. In a disposable authorized desktop profile, use the development workspace to verify course selection, material refresh, session restore after restart and disconnect. To test source review, start the local Flask service using a fresh `CUNYANIMATE_APP_DATA` directory and pass the same private `CUNYANIMATE_LOCAL_TOKEN` to both the service and Electron. Use different terminals with matching configuration or a single launcher. Confirm ready at `http://127.0.0.1:8750/v1/health`. Select the approved PDF and verify the citation opens the correct tenant item and points to the correct physical page. [Desktop service hookup](../../../README.md#run-the-course-workspace) · [Local API run command](../../../services/api/README.md#run)
3. Record development sign-in, authorized download and citation verification individually. Exercise expiry, denied access and in-flight sign-out using fixtures unless the institution supplies an approved live test case. See CA-602 for the installed candidate and local data scenarios. [Targeted Brightspace test](../../../packages/brightspace/README.md#verification) · [CA-602 access matrix](CA-602.md#redacted-access-matrix)
4. Before external generation, confirm the actual speech adapter and disclosure. CA-504 documents Edge Read Aloud and CA-502 describes Azure Speech. With a synthetic prompt, prove that no decision and decline produce zero queued jobs and provider calls. Record affirmative permission separately. Confirm exactly which question, approved excerpts and narration leave the device. [CA-502 consent checks](../wave-05-release-candidate/CA-502.md) · [CA-602 transfer checks](CA-602.md#consent-and-transfer-checks)

## 6. Qualify the installer and run the complete workflow

**Current dependency:** the default Flask entry point uses an unconfigured worker and can return `worker_unavailable` at planning. Basic sign-in and source review can proceed where authorized. Production generation and installed media playback can pass only once the worker is wired and a qualified installer is available. If either is missing, record the dependent cases below as blocked with the reason and continue independent checks. [CA-501 installer status](../wave-05-release-candidate/CA-501.md) · [CA-603 worker finding](CA-603-PREP.md#blockers)

| Check | Steps and expected outcome |
| --- | --- |
| Package identity | Record source SHA, installer filename, SHA-256, signing status, pilot OS and architecture, bundled runtime versions and approved provider configuration. On macOS use `shasum -a 256 <installer>`. Compare the checksum before every pilot run. |
| Clean install and startup | Install on a clean VM or disposable user account, launch from outside the repository, and verify bundled runtime discovery and local API readiness. Confirm that package contents and first-run logs contain no credentials or pilot data. |
| Upgrade and data retention | Upgrade a copy of a synthetic previous profile. Confirm indexed PDF, compatible schema and eligible saved media survive. Relaunch twice and confirm migrations are repeatable and service data stays under the expected profile. |
| Installed end-to-end lesson | Sign in with the approved account, select the authorized PDF, locate the cited physical page, review the disclosure, approve sources and submit. Track planning through playback. Compare the finished lesson, captions and source links with the approved material. |
| Playback and library | Open the finished lesson from the library. Verify play and pause, seeking where supported, caption toggle and keyboard access, then restart and replay the saved video. Delete a disposable test video and verify the entry and media are gone. |
| Recovery | Run approved interruption trials during speech and rendering. On relaunch, record visible job state, retry eligibility, fresh approval if required, and the final media state. Confirm that cancel and stale work cannot publish later. |
| Student observation | Use the CA-601 moderator script and T01–T08 worksheet only with approved participants and consent. Record attempted, completed, assisted and skipped counts per step, usefulness feedback, and candidate identity. |
| Reliability and latency | Run cold starts, repeated submissions and interruptions using the CA-603 roster. Start timing at job submission following approval and stop when video and captions are available from the library. Include retry time. Record both repeated-submission and interruption counts and explain the denominator before comparing to Wave 05. |
| Packaged quality and cost | Play the approved CA-604 batch in-app. Score citation support, correctness, cue timing, visual usefulness and legibility with the rubric. Record every attempted case and any retries. Use the documented paid-cost waiver for the hackathon key and record which configuration the waiver covers. |

[CA-601 protocol](CA-601.md#moderator-script) · [CA-603 reliability plan](CA-603-PREP.md#real-trial-on-pilot-hardware) · [CA-604 quality review](CA-604-REVIEW.md)

## 7. Report and hand off

Use `PASS` when observed behavior meets the expected result, `FAIL` for a reproduced mismatch, `BLOCKED` for a missing dependency or required authorization, and `NOT RUN` for a case left untested. For each failure, give the smallest synthetic reproduction available. If a source or installed check ran against a different commit, configuration, or installer, attribute it to that run. Preserve the previous result when rerunning.

| Check | Source SHA and installer hash | Mode | Expected | Observed and evidence | Status |
| --- | --- | --- | --- | --- | --- |
| Example: desktop-to-Flask approval and retry | `<SHA>` · installer unavailable | Synthetic source | Scoped approval, cancel, retry and completion | `<sanitized command output or log excerpt>` | `<status>` |

Include environment, versions, counts and timing denominators, separate findings for each of the four pilot tracks, issue links, and the resulting candidate decision. When evidence comes from real or restricted materials, keep raw records in the approved pilot location and share aggregate findings or a synthetic reproduction. Close the authorized session and clean up the disposable profile according to the pilot’s retention procedure. [Wave 06 handoff and release gates](README.md) · [Wave 06 merge guide](MERGE_GUIDE.md)

Suggested handoff to the testing session:

> Read `docs/implementation/wave-06-pilot/POST_MERGE_TEST_PLAN.md` in this workspace. Verify the pinned merged source in a separate checkout. Run the automated and manual synthetic checks first, and report results with commands and evidence. When an authorized Brightspace check is ready, open the institutional sign-in window and let me enter my credentials and MFA. Record every remaining blocked installed or live check and its specific dependency.
