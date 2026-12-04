# CA-403 results: durable generation jobs and library operations

Branch `work/ca-403-job-orchestration` from `859d13d`. Nothing committed.

## Command and output

```
bash scripts/check-ca403.sh
```

Fresh venv, then `python -m pytest -q` in `services/api`, then `npm ci && npm run check` in `packages/contracts`.
Result: `159 passed` (120 existing CA-103, CA-203, CA-303 tests plus 39 new in `tests/test_jobs.py`) and
`18 fixtures checked, 0 failure(s)`. The new tests also passed 3 repeated runs with no flakes. They use
events and barriers only, no sleeps.

## Migration

`0004_jobs.sql` adds `evidence_snapshots`, `jobs`, `job_stage_log` and `videos` (schema version 4).
`test_migration_0004_upgrades_schema_3_database` builds a schema-3 database with a synthetic preview row,
upgrades it to 4, reruns (idempotent) and checks the old row is intact. `test_schema_3_database_with_indexed_pdf_upgrades_and_generates` also upgrades a schema-3 database that holds a
synthetic indexed stack lecture PDF, then runs a job to a video whose sources keep the original revision and page 3.
Five existing tests that pinned `schema_version == 3` were updated to 4: `test_health_ready_fields_only`,
`test_restart_reuses_database`, `test_concurrent_migrations_single_version` (`test_api.py`) and the migration tests in
`test_documents.py` and `test_previews.py`.

## Test plan coverage

| Test-plan item | Tests | Status |
| --- | --- | --- |
| Queue and progress | `test_job_id_returned_before_worker_starts_and_progress_is_persisted`, `test_progress_survives_reopening_the_service`, `test_end_to_end_with_worker_loops_and_library`, `test_worker_concurrency_is_bounded`, `test_queued_job_survives_restart_and_waits_for_an_active_scope`, `test_progress_must_move_forward` | pass |
| Stage failure | `test_narration_failure_reports_synthesis_error_and_never_renders`, `test_worker_exception_text_is_never_stored` | pass |
| Concurrent claim | `test_two_worker_loops_cannot_claim_one_job`, `test_claim_race_has_one_winner` | pass |
| Cancellation and account scope | `test_cancel_queued_job_takes_effect_immediately`, `test_cancel_running_job_signals_the_worker_and_publishes_nothing`, `test_cancel_after_completion_is_refused`, `test_invalidating_the_account_before_the_worker_finishes_publishes_nothing`, `test_commit_rechecks_scope_even_without_the_invalidate_sweep`, `test_cross_account_reads_and_deletes_fail_safely` | pass |
| Recovery | `test_interruption_before_database_publication_is_reconciled[after_stage, after_move]`, `test_interruption_after_commit_keeps_the_video`, `test_row_without_files_and_files_without_row_are_removed_on_restart`, `test_partial_deletion_is_recoverable_by_retrying_delete`, `test_partial_deletion_is_finished_on_restart`, `test_shutdown_gives_running_jobs_an_explicit_outcome` | pass |
| Retry and stale sources | `test_retry_creates_a_linked_new_attempt`, `test_regeneration_of_a_completed_job_keeps_the_old_video`, `test_retry_of_unfinished_job_is_refused`, `test_replaced_revision_requires_a_new_preview` | pass |
| Creation, validation, publication gate | `test_job_requests_validate_input_and_course`, `test_job_and_snapshot_are_created_in_one_transaction`, `test_snapshot_keeps_the_approved_evidence`, `test_invalid_worker_output_is_never_published[6 cases]`, `test_valid_manifest_matches_the_worker_output_contract` | pass |
| PR evidence: migration, state transitions, API and worker agree on publish and cleanup | migration test above; transitions queued to running to completed, failed or canceled and `job_not_cancelable` / `job_not_retryable` refusals; every publish test also asserts `media/videos`, `staging` and `work` are empty after a non-publish | pass |

## Acceptance criteria

- Job API returns an ID before rendering and exposes persisted progress; cancel prevents publication; retry is a new linked job: proven (queue/progress, cancel, retry tests).
- Scope reads and writes to the active account, invalidate active operations, coordinate cache and video deletion: proven for jobs, videos and deletion. "Cache" deletion (clearing cached course material) is not part of this ticket's code; see open questions.
- Library entry only after output validation: proven (six invalid-output cases, no row, no files).
- Interruption between file creation and DB publication handled on restart; two workers cannot claim one job: proven (both crash points; barrier tests).

## Publication and reconcile policy

States: `queued` to `running` to `completed`, `failed` or `canceled`; `queued` to `canceled`. Terminal states never change; a retry is a new job.

Claiming: one `UPDATE ... WHERE state='queued' AND job_id=(oldest queued)` inside `BEGIN IMMEDIATE` assigns a random `claim_token`. Only jobs of accounts with an active scope are claimed. Concurrency is `AppConfig.job_concurrency` threads (default 2).

Stages: planning, synthesis, timing, rendering, validation, forward only, each logged in `job_stage_log`. The job-status contract has no `timing`, so it reports `synthesis` there while `stage_detail` is exact. The service moves a job to `validation` itself before checking the manifest if the worker has not.

Publish: (1) the manifest must validate against `worker-output.schema.json`, match the job ID, and each artifact must be a non-empty file that resolves inside the job workspace (symlink escapes rejected); otherwise the job fails `output_invalid`. (2) Files are copied to `media/staging/<video_id>/` under fixed names, (3) the directory is renamed to `media/videos/<video_id>/`, (4) one `BEGIN IMMEDIATE` transaction rechecks the account scope, that the job is `running` and that the claim token and account match, then inserts the video row (paths relative to `media/`, sources and origin links from the snapshot) and sets `completed`. If the recheck fails, the files are removed and no row is written. `videos.job_id` is UNIQUE.

Cancel and invalidation: both update the database first (queued or running to `canceled`, claim token cleared), then signal the running job's cancel event. A worker that ignores the signal still cannot publish, because the commit requires the same claim token and `running` state. Account invalidation (any reason) cancels all of the account's unfinished jobs.

Regeneration: retry also works on a completed job. It creates a new linked job and, when it completes, a second library entry; the old video stays until it is deleted.

Cached course material: clearing it leaves published videos and their snapshots in place; videos go only through `DELETE /v1/videos/{id}`.

Shutdown has two outcomes. An Electron `invalidate` with reason `shutdown` cancels the account's jobs (`canceled`, the usual case the UI sees). A service stop (SIGTERM) fails running jobs with `service_shutdown`:
running jobs become `failed` / `service_shutdown`, queued jobs stay queued for the next start.

Startup reconcile (before workers start; counts only, no paths): running jobs become `failed` / `job_interrupted` keeping their stage; `media/work` and `media/staging` are emptied; `media/videos/*` with no row is removed; rows with missing files are removed with leftovers (the job stays `completed`); rows in `deleting` are finished. Policy is roll back and let the student retry, never roll forward a result whose session is gone.

Deletion: mark the row `deleting` (hidden from all reads), remove the directory, delete the row. A repeated DELETE or a restart completes a partial deletion.

## Files changed

New: `services/api/cunyanimate_api/jobs.py`, `library.py`, `media.py`, `fake_worker.py`, `migrations/0004_jobs.sql`, `services/api/tests/test_jobs.py`, `scripts/check-ca403.sh`, this file.
Edited: `services/api/cunyanimate_api/app.py`, `config.py`, `scope.py`, `__main__.py`, `services/api/README.md`, `packages/contracts/README.md` (routes, new error codes, job and library notes), and the schema-version assertions in `tests/test_api.py`, `test_documents.py`, `test_previews.py`.
No schema or fixture changes. Nothing under `services/generation/` or `docs/` touched.

## Open questions

1. The real worker is not wired in. CA-304's `render_storyboard` returns a path to a `source-manifest.json` with flat artifact strings, not a `worker-output` manifest (no `job_id`, durations or `{path}` objects). CA-403 consumes `worker-output`, with `source_metadata.path` pointing at the CA-304 source manifest. An adapter (progress names `synthesizing/timing/rendering/validating` to the stages here, `total_samples / sample_rate` for duration, `lesson.mp4` / `lesson.vtt` paths) belongs with CA-404 or integration. Until then the default worker fails jobs with `worker_unavailable`. I read `origin/work/ca-404-worker-limits`: its manifest layout is unchanged.
2. Retry reuses evidence through `resolve_preview`, so a retry after the preview TTL (default 30 minutes) or after any account invalidation returns `preview_refresh_required` even if the source is unchanged. Safe but strict; a snapshot-based check would be more lenient. Needs a product call.
3. The job-status schema has no `timing` stage, no parent link and no video ID. I avoided schema changes: timing is reported as `synthesis`, the parent link is stored but not exposed, and the client finds the video through `GET /v1/videos` (each entry carries `job_id`). CA-401 may want these added.
4. `GET .../media/...` needs the bearer token and scope headers, which a bare `<video src>` cannot send. CA-401 will need a blob fetch, a custom protocol in Electron main, or a short-lived media URL.
5. Clearing cached course material (CA-402) does not remove videos; videos reference snapshots, not live documents. Confirm that is the intended behavior.
6. Contract schemas are read from `packages/contracts` by relative path at runtime; packaging (CA-5xx) must ship them or embed a copy.
7. Startup reconcile weakens the "safe for concurrent starts" property of `db.py`: a second process on the same data directory would fail the first one's running jobs and empty its work directory. The claim token still prevents a bad publish. A single service per profile is assumed.
8. Queued jobs resume after restart only once the account scope is re-activated; invalidation cancels them.
