# CA-603 preparation: reliability trial tooling

[CA-603](CA-603.md) · [Wave 06](README.md)

**Status: synthetic preparation, not candidate results.** Nothing here is a release-candidate or pilot result. The CA-603 acceptance boxes stay unticked because they need results from the qualified installer. Source checkpoint for this preparation: Wave 05 `14ae854`, built on the `integration/mvp` tip `687fca9`.

## What was built

All under lane C paths. No change to `apps/`, `services/generation/` or other lanes.

| Item | Path |
| --- | --- |
| Run-record format (JSON lines), validation, read and write | `services/api/reliability/records.py` |
| Calculator CLI (markdown and JSON) | `services/api/reliability/calculate.py` |
| Wave 05 thresholds with citations | `services/api/reliability/thresholds.json` |
| Trial roster with stable question IDs | `services/api/reliability/roster.json` |
| Fixture lessons keyed by question ID (question text lives only here) | `services/api/reliability/fixtures.py` |
| In-process trial runner (Flask test client, CA-403 fake worker) | `services/api/reliability/runner.py` |
| Tests (13) | `services/api/tests/test_ca603_reliability.py` |
| Check script | `scripts/check-ca603.sh` |
| Saved synthetic run | `docs/implementation/wave-06-pilot/ca603-synthetic/` |

**Run record.** One row is one logical submission. Retries are counted in `retry_count` and `started_at` stays at the first attempt, so elapsed time spans retries as the benchmark defines it. Fields: `run_id` (unique), `mode` (`controlled_synthetic` or `live`), `trial_type` (`cold_start`, `subsequent`, `interrupted`), `candidate` (`commit_sha`, `installer_sha256` or `none`; live rows must carry a real hash), `environment` (`machine_model`, `os_build`, `toolkit`, non-secret `provider` settings), `question_id`, `started_at`, `finished_at`, `result`, `failure_stage`, `failure_code`, `assistance_needed`, `retry_count`, `captions_loaded`, `sources_loaded`, and `recovery` (interrupted rows only: `interrupt_stage`, `first_visible_state`, `retry_possible`, `retry_outcome`, `job_state`, `media_state`, `recovered`). Validation is an allowlist, so question text, excerpts, account IDs and paths cannot be added, and provider keys that look like secrets are refused.

**Calculator rules.**
- Completion rate is successful logical submissions divided by all submitted lessons. Cold start and subsequent rows form the denominator. Interrupted runs are reported under recovery, because they are meant to be stopped. Say so in the readout.
- Latency is request-to-playable over successful submissions, including retries, nearest rank. The CA-504 `distribution` function is loaded by file path from `services/generation/ca504/metrics.py` rather than copied. Percentiles are shown only at 5 samples (p50) and 20 samples (p95), set in `thresholds.json`. Below that the raw values are listed. This minimum is a team choice, not from Wave 05. Please confirm or change it.
- Controlled synthetic and live rows get separate sections and are never pooled.
- Threshold statuses: `pass`, `fail`, `insufficient_samples`, `no_data`.

**Thresholds loaded.** Completion 1.0 over at least four repeated submissions, and planner-to-playable p95 at or below 35 s, both from the CA-504 "Provisional targets" section. The toolkit render p95 of 32 s is not checked because the calculator has no render timing. Interruption recovery has no numeric Wave 05 target. I set it to 100% of interrupted runs verified as recovered, derived from the CA-503 recovery results. Captions and sources must load on every completed run (CA-603 step 3).

**Runner.** `python -m reliability run` drives `roster.json` through Flask in-process with the CA-403 fake worker. Cold starts get a clean profile each time. Subsequent runs reuse the latest cold-start profile. Interruption blocks the worker mid-stage, starts a second app on the same app-data directory (the CA-503 stand-in for a killed process), then checks the first visible state, the media directories, the direct retry (which must answer `409 preview_refresh_required`), a fresh approval that completes, and that the old process cannot publish late. A run is `recovered: true` only if all of that holds. A test forces a leftover directory and confirms the flag then stays false.

The production worker is not wired into Flask. `create_app` falls back to `UnconfiguredWorker` in the service entry point, so the runner uses the fake worker only. There is no option to run it against a real worker yet.

## Checks

`scripts/check-ca603.sh` runs a fresh venv, the new tests, the full `services/api` suite and the contracts check. Result on this host: 13 new tests passed, 344 passed in the full suite (331 existing plus 13), contracts 18 fixtures and 0 failures. The new tests were also run 3 more times alone, 13 passed each time, no flakes. They use hand-computed rows and an injected counter clock, with no sleeps. Generation tests are left to `check-ca503.sh`, and ffmpeg is not installed here.

Test plan coverage: measurement sanity (denominator, elapsed arithmetic, nearest-rank percentiles, retries, failures) is in the calculator tests. Repeatability (one success case run five times, same result, captions, sources) and interruption (synthesis and rendering, recovered only when verified) are in the runner tests. The installer-dependent parts are not covered.

## Synthetic run (not candidate results)

Run on a development Mac (`Mac17,4`, build `25G83`), commit `687fca94ccff56ed85ab7b4b6af34d7436055255`, installer `none`, fake worker, no provider, no network. Files: `ca603-synthetic/records.jsonl` (14 redacted rows), `summary.md`, `summary.json`.

| Trial type | Runs | Completed |
| --- | ---: | ---: |
| cold_start | 4 | 4 |
| subsequent | 6 | 6 |
| interrupted | 4 | 0 (by design) |

- Completion: 10 of 10 (100%).
- Latency: 10 samples, p50 0.012 s, p95 not reported (needs 20). Raw values 0.011 to 0.014 s. These measure the fake worker and the Flask round trip only. They say nothing about real generation or the 35 s target.
- Failures: none. Retries: 0. Assistance: 0.
- Recovery: 4 of 4 interrupted runs verified as recovered (2 at synthesis, 2 at rendering). First visible state `failed:job_interrupted`, no media left behind, fresh approval completed.
- Captions and sources loaded on 10 of 10 completed runs.
- Threshold table: completion, recovery and captions/sources pass on the synthetic data, p95 is `insufficient_samples`. These pass statuses prove the arithmetic only.

## Real trial on pilot hardware

Prerequisites: qualified installer and its SHA-256, the approved candidate commit, live authorization, and the roster agreed with the other Wave 06 owners.

1. Record the candidate. On the pilot Mac: `shasum -a 256 <installer>`, `sysctl -n hw.model`, `sw_vers -buildVersion`.
2. For each roster entry, run the installed app from a clean profile (cold start) or the same profile (subsequent). For interrupted trials, quit or kill the app during speech synthesis or render, relaunch, and note the first visible recovery state, whether retry is offered, and the resulting job and media state. Use stable `question_id` values from `roster.json`.
3. Write one JSON line per run into `records-live.jsonl` with `mode` set to `live` and the real installer hash. Example shape (values are placeholders):
```json
{"run_id":"live-001","mode":"live","trial_type":"cold_start","candidate":{"commit_sha":"<40 hex>","installer_sha256":"<64 hex>"},"environment":{"machine_model":"<model>","os_build":"<build>","toolkit":"<toolkit sha>","provider":{"planner":"<name>","speech":"<name>"}},"question_id":"stack-p3","started_at":"<ISO with timezone>","finished_at":"<ISO with timezone>","result":"completed","failure_stage":null,"failure_code":null,"assistance_needed":false,"retry_count":0,"captions_loaded":true,"sources_loaded":true,"recovery":null}
```
4. Validate and calculate:
```sh
cd services/api
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m reliability validate records-live.jsonl
.venv/bin/python -m reliability calculate records-live.jsonl --markdown summary-live.md --json summary-live.json --label "CA-603 live pilot results"
```
5. Re-run `scripts/check-ca603.sh` on the candidate commit, then attach commit SHA, installer hash, sample counts, redacted rows, the threshold table and issue links to the PR. Keep controlled synthetic rows in a separate file.
6. For a controlled run once the production worker is wired, the runner needs a worker option. That is not built.

## Blockers

1. No qualified installer, so no installer SHA-256, pilot OS or clean-install trials (CA-501).
2. The production worker is not connected to Flask. A job in the service entry point fails with `worker_unavailable`.
3. No ffmpeg on this Mac, so the real renderer path cannot run here.
4. Live provider access is not authorized, and the speech provider conflict (Edge Read Aloud in CA-504, Azure Speech in the CA-502 consent draft) is open.

## Open questions

- Confirm the minimum sample sizes (5 for p50, 20 for p95), or give the pilot sample plan.
- Confirm that interrupted runs stay out of the completion denominator.
- Confirm the recovery target (100% verified). Wave 05 gives no number.
- Latency definition on the installed build: the start point here is job submission after preview approval, and the stop point is video and captions fetched from the library. Align with lane A if the desktop measures differently.

## Draft issue texts

No GitHub issues were opened. One reproducible problem was found.

**Draft: service entry point has no generation worker, so every submitted job fails**
- Synthetic input: the stack fixture lesson (`stack_lesson.json`), approved preview, `POST /v1/jobs`.
- Environment: commit `687fca9`, `create_app(config)` as called by `python -m cunyanimate_api` (no worker argument), macOS, Python 3.13.
- Expected: the job runs the production generation worker and ends `completed` with a playable MP4 and captions.
- Observed: the job ends `failed` at stage `planning` with error code `worker_unavailable` ("No generation worker is available."). Reproduced by running one job with `UnconfiguredWorker` in the runner profile.
- Impact: blocks every live CA-603 trial and the CA-504 end-to-end latency measurement.
