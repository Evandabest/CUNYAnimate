# CA-203 results

## Migration

`0002_documents.sql` applies cleanly on a fresh database and is a no-op on rerun. Test: `test_migration_0002_creates_tables_and_fts` (documents, revisions, chunks, `chunks_fts` exist; version 2). Existing CA-103 tests now expect schema version 2 and two migration rows.

Design: `documents` is unique on (account, course, document). `revisions` is unique on (document row, source_revision). `chunks` carries the 1-based `page`. `chunks_fts` is an external-content FTS5 table whose rowid is `chunks.id`, kept in step by insert and delete triggers.

## Test plan

| Item | Tests (`services/api/tests/test_documents.py`) | Status |
| --- | --- | --- |
| Page provenance | `test_page_provenance`, `test_fts_rowid_maps_to_chunk`, `test_chunks_never_cross_pages` | pass |
| Repeat ingestion | `test_repeat_identical_is_unchanged_without_new_chunks`, `test_changed_bytes_replace_searchable_revision`, `test_same_revision_id_with_different_bytes_conflicts` | pass |
| Atomic update | `test_write_failure_keeps_previous_revision[after_chunks]`, `[after_pointer]`, `test_extraction_failure_keeps_previous_revision`, `test_failed_update_input_keeps_previous_revision` | pass |
| Input failures | `test_malformed`, `test_encrypted`, `test_image_only`, `test_oversized_bytes`, `test_oversized_pages` (each checks code, safe message, empty temp dir, no rows) | pass |
| Account isolation | `test_same_document_id_across_accounts_is_isolated` | pass |
| Auth, scope, metadata | `test_documents_requires_bearer_token`, `test_documents_requires_active_scope`, `test_scope_mismatch_and_invalidate`, `test_scope_endpoint_rejects_bad_body`, `test_invalid_metadata_rejected_before_parsing`, `test_non_json_metadata_and_missing_file`, `test_config_rejects_bad_limits` | pass |

## Check

Command: `bash scripts/check-ca203.sh` (fresh temp venv, pip install, pytest, `npm ci`, `npm run check`).
Output summary: `80 passed`; contracts `18 fixtures checked, 0 failure(s)`; exit 0.

## Files changed

- New: `services/api/cunyanimate_api/{ingest,pdf_extract,scope,errors}.py`, `migrations/0002_documents.sql`, `services/api/tests/{test_documents.py,pdf_factory.py}`, `scripts/check-ca203.sh`, this file.
- Edited: `services/api/cunyanimate_api/{app,config}.py`, `services/api/requirements.txt` (adds `pypdf==7.2.0`, BSD), `services/api/tests/test_api.py` (schema version 1 to 2), `services/api/README.md`, `packages/contracts/README.md` (route table, error codes, ingestion, page convention, scope endpoint), `docs/implementation/wave-02-core-components/CA-203.md` (acceptance ticked).
- No schema or fixture changes.

## Open questions

1. Account scope handling did not exist. Added the minimum: `POST /v1/account-scope` (in memory) and the `X-Account-Scope` request header carrying `scope_token`. Lanes A and C (CA-301/401/402) should confirm the header name and the multipart request shape (`metadata` + `file`).
2. Same bytes under a new `source_revision` returns `unchanged` with the stored revision, not the caller's. Confirm this is wanted for pinning.
3. Same `source_revision` with different bytes returns `409 revision_conflict`. Confirm.
4. Superseded revisions are deleted, not kept. Previews pinned to an old revision become stale, matching the contract. Confirm no history is needed.
5. Scopes are not persisted; Electron must re-activate after a service restart.
6. Encrypted PDFs are rejected even when the empty password would open them.
7. Encrypted test fixture uses RC4-128, so no `cryptography` dependency is needed.
