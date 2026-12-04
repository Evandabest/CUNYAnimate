# CA-503 results: security and reliability checks (fixture build)

Branch `work/ca-503-security-reliability` at the `integration/mvp` tip `8b2b93c`, plus the uncommitted files listed at the end. Environment: macOS arm64, Python 3.13.9, Node v26.14.0 (the repo asks for 24.x). No `ffmpeg` or `ffprobe`. No provider credentials, no network use by any test. Nothing here ran on the packaged installer or on the real worker adapter.

## Commands and output

| Command | Result |
| --- | --- |
| `bash scripts/check-ca503.sh` (fresh venv, provider env vars unset) | exit 0 |
| step 1: `pytest -q` in `services/api` | 331 passed (166 existing, 165 new) |
| step 2: `CA503_PROFILE=clean pytest -q tests/test_ca503_*.py` | 93 passed |
| step 2: `CA503_PROFILE=schema3 pytest -q tests/test_ca503_*.py` | 93 passed |
| step 3: `pytest -q services/generation` with 11 ffmpeg tests deselected | 54 passed, 11 deselected (SKIP, see below) |
| step 4: `npm run check` in `packages/contracts` | 18 fixtures checked, 0 failures |
| Flake check: `pytest -q tests/test_ca503_*.py` three times, both profiles | 165 passed, 165 passed, 165 passed |
| Without the deselects, `pytest -q services/generation` | 55 passed, 10 failed, all `FileNotFoundError: 'ffmpeg'` or "Install ffprobe and ffmpeg" (Wave 04 recorded 231 passing, 166 + 65, on a machine with ffmpeg) |
| `npm ci` (online, scratch cache), Node 26.14 | PASS (the `--offline` form fails with `ENOTCACHED` on an empty cache; that is an environment limit, not a product failure) |
| `npm run typecheck`, `npm run build` | PASS, PASS |
| `npm test --workspace @cunyanimate/brightspace`, `npm run test:sync --workspace @cunyanimate/desktop` | 7 of 7 passed, 11 of 11 passed |
| `npm run smoke` | 13 Electron smoke scenarios passed |

Counts for this ticket: **PASS 46 matrix rows, FAIL 0, SKIP 13** (matrix below).

## Setup

- `scripts/check-ca503.sh` builds a fresh venv from `services/api/requirements-dev.txt` and `services/generation/ca204/requirements.txt`. `OPENAI_API_KEY`, `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION` are unset. If `ffmpeg` and `ffprobe` exist the generation suite runs in full. If not, the script prints a SKIP line and deselects the 3 ffmpeg-dependent test functions (11 cases).
- `tests/ca503_support.py` holds the shared fixtures. Account A (`acct-1`, scope `scope-1`) and account B (`acct-2`) share course ID `course-1`, document ID `stack-lecture` and revision `rev-a1`. B's page 3 carries the marker `BRAVOMARKER`. The question is the Wave 03 stack question and the excerpt is the indexed stack PDF page 3 (`tests/fixtures/stack_lesson.json`).
- Profiles: `clean` starts from an empty app-data directory. `schema3` builds a Wave 03 database (migrations up to 3), indexes the synthetic stack PDF, then lets `create_app` upgrade it to 4. The profile switch is limited to the CA-503 tests because older tests assert empty-database counts. `CA503_PROFILE` selects one profile. The default runs both.
- Fixtures replace OpenAI, Microsoft TTS and the toolkit: the CA-403 `FakeWorker` (wrapped by `SpyWorker`, which records the snapshot handed to the worker), the CA-204 `FixtureStoryboardPlanner`, and a deterministic voice and renderer for the CA-304 `render_storyboard`.
- The production worker adapter does not exist in the tree. The job manager default is still `UnconfiguredWorker`. Handoff tests use the fake worker. **Production adapter pending CA-504.**

## Result matrix

Test names are in `services/api/tests/` (`test_ca503_boundary.py` = B, `test_ca503_workflow.py` = W, `test_ca503_media.py` = M, `test_ca503_diagnostics.py` = D). Each runs on both profiles unless noted. PASS means the fixture test passed here.

### Scope and authentication

| Check | Result | Test |
| --- | --- | --- |
| Every route is covered by the boundary table | PASS | B `test_every_route_is_covered` |
| Missing, empty, malformed, wrong-scheme (`Basic`, `Token`, lowercase `bearer`, no scheme) and wrong-token bearer gets 401 on every route, valid scope never substitutes | PASS | B `test_bad_credentials_get_401_on_every_route` (13 variants) |
| Rejected requests change no state | PASS | B `test_bad_credentials_do_not_change_state` |
| Missing, empty, unknown or altered scope gets 403 `account_scope_inactive` on every scoped route | PASS | B `test_missing_or_invalid_scope_gets_403_on_every_scoped_route` |
| Invalidated scope (all 4 reasons) gets 403 on every scoped route | PASS | B `test_invalidated_scope_gets_403_on_every_scoped_route_and_old_token_stays_dead` |
| Mismatched scope: B scope uploading for A is refused, a scope token cannot move accounts | PASS | B `test_scope_of_another_account_is_never_accepted_for_foreign_resources` |
| Malformed account-scope bodies are rejected with 400 and no state change | PASS | B `test_account_scope_rejects_malformed_bodies_safely` (10 bodies) |
| Non-loopback host refused (`0.0.0.0`, `::`, LAN IPs, hostnames, empty) | PASS | B `test_non_loopback_host_is_refused`, `test_loopback_hosts_are_accepted` |
| Launch with a non-loopback host exits, never listens, creates no data, prints no token | PASS | B `test_launch_with_non_loopback_host_exits_without_listening_or_leaking_the_token` |
| Error bodies contain no paths, excerpts, questions, tokens or exception text, and validate against `service-error` | PASS | B `test_error_bodies_never_contain_paths_questions_excerpts_or_tokens` (16 requests), `test_unhandled_exception_returns_a_generic_error`, `test_oversized_upload_is_refused_without_echoing_content`, `assert_safe` in every 401 and 403 test |
| Foreign `Host` header still needs the token, health exposes only fixed fields | PASS | B `test_foreign_host_header_still_needs_the_token` (no Host allowlist, see open questions) |
| A and B with overlapping course, document and revision IDs get separate evidence | PASS | W `test_overlapping_ids_keep_evidence_separate` |
| No account sees another's preview, job status, library, media or delete | PASS | W `test_account_cannot_resolve_or_submit_another_accounts_preview`, `test_job_status_library_and_media_are_scoped_per_account` |
| One account's source-cache clear leaves the other searchable | PASS | W `test_clearing_one_accounts_source_cache_leaves_the_other_searchable` |
| Desktop preload and IPC call the jobs and videos routes | SKIP | The desktop preload exposes only sign-in, sync, preview and approval calls. Job and library calls are not wired (CA-501). The desktop sends `Authorization: Bearer`, `X-Account-Scope` and `contract_version` 1.0.0 for the routes it does use (`apps/desktop/src/main/document-sync.mts`), which match the boundary tests. |

### Combined-workflow handoffs

| Check | Result | Test |
| --- | --- | --- |
| Approved preview ID goes to a job, the worker receives the same question and excerpts, and the video keeps revision `rev-a1`, page 3 and origin link, in the library entry and the stored source file | PASS | W `test_approved_preview_reaches_the_worker_unchanged_and_the_video_keeps_revision_and_page` |
| Wrong course and replaced revision never reach the worker | PASS | W `test_job_for_the_wrong_course_or_a_replaced_revision_never_reaches_the_worker`, `test_unsynced_source_after_unavailable_notice_needs_a_new_preview` |
| Cancel blocks late output (a worker that ignores cancel and returns later) | PASS | W `test_cancel_blocks_late_output` |
| Account switch blocks late output: scope invalidated as `account_switch`, as `sign_out`, and scope token rotated for the same account | PASS | W `test_account_switch_blocks_late_output` (3 forms) |
| Reconnect with the same scope token keeps a running job and earlier approvals | PASS | W `test_reconnect_with_the_same_scope_token_keeps_the_running_job_and_previews` |
| Service restart then reactivation serves the same library and media | PASS | W `test_service_restart_reconnect_serves_the_same_library_after_reactivation` |
| Denied download: no token, no scope, wrong scope, non-served kind, traversal, row pointing outside media, missing file | PASS | W `test_media_downloads_are_denied_without_credentials_scope_or_file` |
| Delete failure is hidden, then recoverable, with no leftover files or rows | PASS | W `test_video_delete_failure_is_hidden_then_recoverable_and_leaves_no_files_or_rows` |
| Publish-time failure leaves nothing and returns a safe code | PASS | W `test_cleanup_failure_during_publish_leaves_nothing_and_reports_a_safe_code` |
| Source-cache clear cancels unfinished jobs and keeps saved videos | PASS | W `test_cache_clear_cancels_unfinished_jobs_and_keeps_saved_videos` |
| Deleting a video removes its files and row (snapshot retention pinned, see open questions) | PASS | W `test_deleting_a_video_removes_files_and_library_row_but_keeps_the_evidence_snapshot` |
| Real worker adapter through the job manager | SKIP | Not in the tree. Fake worker used. Pending CA-504. |
| Desktop approval to job submission to library playback | SKIP | Pending CA-501 (desktop shows `generation_unavailable`). |

### Recovery

| Check | Result | Test |
| --- | --- | --- |
| Interrupt at planning, synthesis, timing and rendering then restart: `job_interrupted` with the stage kept, work and staging cleaned, late result from the dead process cannot publish | PASS | W `test_interruption_at_each_stage_reports_job_interrupted_cleans_up_and_needs_a_fresh_preview` (4 stages) |
| A fresh preview is required: retry after restart returns `preview_refresh_required`, nothing runs, a new preview completes | PASS | same test |
| Interruption between staging and commit is reconciled | PASS | Existing `test_interruption_before_database_publication_is_reconciled` (CA-403), run in the full suite |
| Queued jobs resume after scope reactivation and not before | PASS | W `test_queued_job_resumes_after_scope_reactivation` |
| Sign-out cancels the signed-out account's queue and does not block the other account | PASS | W `test_queued_job_of_an_inactive_account_waits_while_the_other_account_runs` |
| Completed video survives two restarts with identical bytes, then deletes with files gone | PASS | W `test_completed_video_survives_restart_and_stays_deletable` |
| Clean profile and schema-3 profile (indexed stack PDF, upgrade to 4) | PASS | every CA-503 test runs on both. Also the existing `test_schema_3_database_with_indexed_pdf_upgrades_and_generates` and `test_migration_0004_upgrades_schema_3_database` |

### Media pipeline

| Check | Result | Test |
| --- | --- | --- |
| Failure at planning, synthesis, timing, rendering or validation enters no later stage and publishes nothing | PASS | M `test_failure_at_a_stage_never_reaches_later_stages` (5 stages, both profiles) |
| Validated script precedes audio: invalid script (no scenes, unknown citation, bad source page) triggers no audio and no render | PASS | M `test_invalid_script_stops_before_any_audio_or_render` (3 cases). Also generation `test_invalid_frozen_input_fails_before_synthesis` |
| All narration is synthesized before the toolkit runs, and the toolkit receives the measured timeline (total samples equal the measured audio, frames sum to the total) | PASS | M `test_script_is_validated_before_audio_and_toolkit_gets_the_measured_timeline`. Media validation is a no-op there. |
| Injected voice failure (first or second scene) stops before the toolkit and cleans up | PASS | M `test_voice_failure_stops_before_the_toolkit_and_cleans_up`. Also generation `test_azure_failure_cleans_workspace_and_skips_render` (4 codes), `test_render_waits_for_every_scene_clip` |
| Injected toolkit failure stops before validation and leaves no output | PASS | M `test_toolkit_failure_stops_before_validation_and_leaves_no_output` |
| Injected OpenAI failures yield no storyboard | PASS | Existing generation tests `test_openai_accepts_typed_evidence_failures`, `test_openai_rejects_unusable_responses`, `test_http_errors_return_safe_typed_result` |
| Real ffprobe validation, timeline and scene mapping in the generation suite | SKIP | No `ffmpeg` or `ffprobe` on this machine: `test_scene_mapping_and_cumulative_samples`, `test_cue_timing_and_fresh_audio`, `test_invalid_staged_media_is_removed` deselected (11 cases) |
| Caption and scene alignment in the packaged fixture output | SKIP | Installer pending CA-501 (and ffmpeg) |
| Live OpenAI, Microsoft TTS and toolkit render through the service | SKIP | Live providers are out of scope without authorized credentials. Fixtures only. |

### Observability

| Check | Result | Test |
| --- | --- | --- |
| Events carry a redacted event ID, stage, elapsed time, result and failure category, computed from known timestamps (5 stages, failed, canceled, queued-cancel, still running) | PASS | D `test_events_carry_stage_duration_result_and_category_and_the_rate_is_computable` |
| Aggregate completion rate (1 of 3 finished started jobs) and per-stage mean and max durations | PASS | same test |
| Payloads contain none of: question, excerpt text, tokens, account, course, document, revision, job and preview IDs, paths, provider variable names | PASS | D `test_events_and_summary_contain_no_sensitive_fixture_markers` |
| Event IDs are opaque, stable and unique | PASS | D `test_event_ids_are_opaque_stable_and_unique` |
| Unknown or hostile error codes are reported as `other` | PASS | D `test_unknown_error_codes_are_reported_as_other_and_never_echoed` |
| Restart-interrupted job appears as failed, `job_interrupted` | PASS | D `test_interrupted_job_is_reported_as_a_failed_completion_after_restart` |
| No jobs gives no rate | PASS | D `test_no_jobs_means_no_rate` |
| Events emitted by a real generation run with real provider timings | SKIP | Pending CA-504. The CA-304 manifest has `render_seconds` and `wall_seconds`, which the service does not read. |

### Packaged regression (installer pending CA-501)

| Check | Result |
| --- | --- |
| Health on the candidate installer | SKIP: installer pending CA-501 |
| Course-to-video fixture flow | SKIP: installer pending CA-501 |
| Caption playback | SKIP: installer pending CA-501 |
| Cancel | SKIP: installer pending CA-501 |
| Restart | SKIP: installer pending CA-501 |
| Deletion | SKIP: installer pending CA-501 |

### Desktop checks from the Wave 04 baseline

| Check | Result |
| --- | --- |
| `npm ci`, desktop typecheck and build, 11 sync and session tests, 7 Brightspace tests, 13 Electron smoke scenarios | PASS with an online install on Node 26.14 (the repo pins 24.x; rerun on Node 24 at the exit check) |

## What can run later on the packaged app

Health, sign-in then course-to-video flow, caption playback, cancel, restart then `job_interrupted` then fresh approval, library delete, account switch during a job, and the loopback 401 and 403 checks with the real token (curl against the packaged service port). The synthetic fixtures (stack PDF, page 3) and `scripts/check-ca503.sh` assertions on stage order and status codes carry over. Event output, the media file checks and the schema-3 upgrade need the packaged app's profile directory.

## Failures for other lanes

No product bug was found. One environment failure, not fixed here:

1. CA-404 (lane D), macOS arm64, no `ffmpeg`: `python -m pytest -q services/generation` gives 10 failures in `ca304/tests/test_worker.py` with `FileNotFoundError: 'ffmpeg'`. The tests have no skip marker. Suggested: `pytest.mark.skipif(shutil.which("ffmpeg") is None)`.

## Lane-C fixes

None needed for existing code. Added `services/api/cunyanimate_api/diagnostics.py` (see below).

## Diagnostics design (provisional)

No event path existed in the service or the worker. `diagnostics.py` derives events on demand from `jobs` and `job_stage_log`, so no migration and no new store. Fields: `event_id` (SHA-256 of the job ID, shortened), `kind` (`start`, `stage`, `complete`), `stage`, `at` (start only), `elapsed_ms`, `result`, `failure_category` (fixed codes from `SAFE_ERRORS` and `CANCEL_REASONS`, else `other`). Completion rate is completed divided by finished, counting only jobs that started running. Queued-then-canceled jobs and jobs still running are excluded.

## Skipped live-provider cases

OpenAI planning, Microsoft Speech synthesis, live Brightspace and a real toolkit render through Flask were not run: no authorized credentials and the worker adapter (CA-504) is not wired. They stay open for the live smoke in the Wave 05 exit check.

## Open questions

1. Event shape for lanes A and D (diagnostics above): field names, the completion-rate denominator, whether events must be stored or exported, and retention. Lane D may want `render_seconds` and `wall_seconds` from the CA-304 manifest.
2. `evidence_snapshots` (question and excerpts) and `jobs` rows outlive a deleted video and a cache clear. The test pins this. Product call: delete them with the video?
3. No Host header allowlist. A DNS-rebinding page cannot read protected routes without the bearer token. Health is open and returns fixed fields. Add an allowlist? It may affect lane A.
4. Retry after any account activation returns `preview_refresh_required` even when the source is unchanged (from CA-403, behavior kept).
5. Whether the desktop can read the library and job status over IPC is untested until CA-501.

## Acceptance criteria

- Box 1 (measured events) is ticked in `CA-503.md` as proven on the service path with the fixture worker. The event shape is provisional.
- Box 2 (failures recorded and fixes verified on the integration build) stays unticked: nothing ran on a combined build with a real worker.
- Box 3 (packaged candidate) stays unticked.

## Files

New: `scripts/check-ca503.sh`, `services/api/cunyanimate_api/diagnostics.py`, `services/api/tests/ca503_support.py`, `test_ca503_boundary.py`, `test_ca503_workflow.py`, `test_ca503_media.py`, `test_ca503_diagnostics.py`, and this file. Edited: `docs/implementation/wave-05-release-candidate/CA-503.md` (one box). Nothing committed.
