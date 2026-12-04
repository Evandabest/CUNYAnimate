# CA-303 results

Route: `POST /v1/previews` (bearer token plus `X-Account-Scope`). Resolver: `cunyanimate_api.previews.resolve_preview` (CA-403 boundary, no HTTP route). Migration: `0003_previews.sql`. Fixture: `tests/fixtures/stack_lesson.json` (stack excerpt from the CA-204 fixture on page 3 of `stack-lecture`, plus a related queue lecture).

## Test plan (all in `services/api/tests/test_previews.py`)

| Item | Tests | Status |
| --- | --- | --- |
| Ranking and provenance | `test_smoke_stack_question_ranks_page_3_first`, `test_fixture_text_matches_ca204_approved_evidence`, `test_excerpt_maps_to_stored_revision_and_page`, `test_excerpt_count_and_length_capped` | pass |
| Scope | `test_accounts_and_courses_are_isolated`, `test_account_comes_from_scope_not_body`, `test_document_filter_limits_results` | pass |
| Snapshot | `test_untouched_preview_resolves_to_displayed_evidence`, `test_replaced_revision_requires_refresh`, `test_expired_preview_requires_refresh`, `test_scope_invalidation_requires_refresh`, `test_other_account_and_unknown_id_are_indistinguishable`, `test_preview_ids_are_random_and_long`, `test_stored_row_has_refs_not_excerpt_text`, `test_cleanup_removes_only_long_expired_rows`, `test_logs_exclude_question_and_excerpt` | pass |
| Input | `test_empty_or_unsearchable_question_is_a_clear_error`, `test_bad_request_shapes`, `test_no_hits_is_insufficient_evidence_and_stores_nothing`, `test_punctuation_is_plain_text_and_never_raises` (12 cases), `test_query_is_bounded_and_quoted`, `test_repeat_is_stable`, `test_ties_break_by_document_then_page` | pass |
| Contracts | Preview response validated against `preview.schema.json`; resolver output validated against `approved-evidence.schema.json` and accepted by the CA-204 `prepare_evidence` (`test_resolved_evidence_is_accepted_by_ca204_planner`); errors validated against `service-error.schema.json` | pass |
| Auth, migration | `test_requires_token_and_scope`, `test_migration_0003_creates_previews` | pass |

## Check

Command: `bash scripts/check-ca303.sh` (fresh temp venv, pip install, pytest, `npm ci`, `npm run check`).
Output summary: `120 passed` (80 existing, 40 new cases incl. parametrized); contracts `18 fixtures checked, 0 failure(s)`; exit 0.

## Design notes

- Query: lowercase letter/digit terms, stopwords dropped, at most 12 terms, each double-quoted and joined with OR, so operators and punctuation are plain text. Rank is bm25, then document_id, page, chunk_index.
- Limits (config): 5 excerpts, 600 characters each, TTL 1800 s, retention 86400 s after expiry (purged on later preview creation).
- Previews store evidence references (document, revision, page, chunk id). The resolver re-reads the chunk and requires it to belong to the document's current active revision.
- Scope invalidation marks that account's previews invalid.
- No logging was added, so questions and excerpts never reach logs.

## Files changed

- New: `cunyanimate_api/previews.py`, `cunyanimate_api/migrations/0003_previews.sql`, `tests/test_previews.py`, `tests/fixtures/stack_lesson.json`, `scripts/check-ca303.sh`, this file.
- Edited: `cunyanimate_api/app.py` (route, invalidate hook), `cunyanimate_api/config.py` (preview settings), `tests/test_api.py` and `tests/test_documents.py` (schema version 2 to 3), `services/api/README.md`, `packages/contracts/README.md` (route, error codes, preview section), `docs/implementation/wave-03-grounding-and-rendering/CA-303.md` (acceptance ticked).
- No schema or shared fixture changes.

## Open questions

1. Origin link: the `preview` schema forbids extra excerpt fields, so the HTTP response cannot carry it. The resolver returns it separately as `origin_links`. Adding an optional `origin_link` per excerpt would be a shared schema change for lanes A and D to approve.
2. Insufficient evidence is `422 insufficient_evidence` (no preview stored), not a 200 with empty excerpts, because `approved-evidence` requires at least one excerpt. Confirm.
3. Resolver has no HTTP route (the contract lists none). CA-403 calls it in process. Confirm, and confirm the approval step that sets `approved_at` (currently the resolve time).
4. New codes: `insufficient_evidence` (422), `preview_refresh_required` (409), `preview_not_found` (404, also used for another account's preview).
5. A question made only of stopwords or punctuation returns `400 invalid_request`.
6. Excerpts are clipped chunks (600 characters), so one page may show a partial chunk.
