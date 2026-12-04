# CUNYAnimate contracts (v1)

Versioned JSON Schemas (draft 2020-12) and synthetic fixtures shared by the desktop app (A), Brightspace client (B), local service (C) and generation worker (D). The contract version is `1.0.0`. A standalone service-error response may omit `contract_version`. The other payload schemas require it. All IDs are opaque strings and support equality comparisons only.

Check both validators with `bash scripts/check-ca103.sh` from the repo root, or `npm ci && npm run check` here (TypeScript, ajv) and `pytest` in `services/api` (Python, jsonschema). Both read `fixtures/v1/index.json`, which maps each fixture file to its schema and expected result (`valid` or `invalid`). Fixtures are synthetic: no real names, tenants, courses or students.

## Contracts

| Schema | Producer | Consumer |
| --- | --- | --- |
| `connection-state` | B (Brightspace client, via A's Electron main) | A (UI) |
| `source-metadata` | B | A (forwards to C), C |
| `service-error` | C | A (preload bridge, UI), D |
| `account-scope` | A (Electron main) | C |
| `preview` | C | A (UI) |
| `approved-evidence` | C (snapshot of the preview the student approved) | D |
| `job-status` | C | A (UI) |
| `worker-output` | D | C |

## Local API routes and implementing tickets

| Route | Ticket |
| --- | --- |
| `GET /v1/health` | CA-103 (implemented) |
| `POST /v1/documents` | CA-203 (implemented; called by CA-302) |
| `POST /v1/previews` | CA-303 (implemented) |
| `POST /v1/source-cache` | CA-402 (implemented) |
| `POST /v1/jobs`, `GET /v1/jobs/{id}`, cancel, retry | CA-403 (UI in CA-401) |
| `GET/DELETE /v1/videos...` | CA-403 (UI in CA-401) |
| `POST /v1/account-scope` (activate/invalidate) | Contract defined here (`account-scope`), minimal service handling added in CA-203, used by CA-402 and CA-302 |

CA-103 also ships `GET /v1/fixture/ping`, a protected fixture route that exists only to prove authentication.

## Conventions

**Errors.** The Flask service returns `{"error": {"code": "<stable_snake_code>", "message": "<safe text>", "request_id": "<request ID>"}}`. The schema allows an optional top-level `contract_version` and an optional `error.request_id`. Flask includes the request ID in the response body and the `X-Request-ID` header. Current error codes include `unauthorized`, `not_found`, `method_not_allowed`, `internal_error`, `invalid_request`, `account_scope_inactive`, `account_scope_mismatch`, `revision_conflict`, `pdf_malformed`, `pdf_encrypted`, `pdf_image_only`, `pdf_too_large` (bytes), `pdf_too_many_pages`, `insufficient_evidence`, `preview_refresh_required` and `preview_not_found`. Error messages exclude course content and paths.

**Authentication.** Protected calls send `Authorization: Bearer <local token>`. Electron main supplies the per-launch token to the service through a private bootstrap channel (CA-301/CA-401); the renderer never sees it.

**Account scope.** After a successful sign-in, Electron main sends `account-scope` with `action: "activate"`, the opaque `account_id` and an opaque `scope_token`. The service treats ingestion, previews, jobs and videos as belonging to that account only. On sign-out, session expiry, account switch or shutdown, Electron main sends `action: "invalidate"` with `account_id` and a `reason`; the service drops the scope and rejects further calls that carry it. Brightspace session material never crosses this boundary.

**Opaque fields.** `account_id`, `course_id`, `document_id`, `preview_id`, `job_id`, `scope_token`, `source_revision`, `revision_hint` and `request_id` are opaque strings. Equality is the only valid operation on them.

**Pinning a source revision.** `source-metadata` requires `source_revision`. Each `preview` excerpt names `document_id`, `source_revision` and `page`. `approved-evidence` copies those excerpts, so generation uses exactly the revision the student saw. If the source changes, the preview is stale and must be recreated.

**Worker artifacts.** The worker writes into a per-job workspace and reports a `worker-output` manifest: `job_id`, then relative POSIX paths (no leading `/`, no `..`) for the `video` (`.mp4`), `captions` (`.vtt` or `.srt`) and `source_metadata` (`.json`), plus durations in seconds. The service validates and moves staged files into the private media directory; paths are never trusted as absolute.

**Job states.** `queued` then `running` then one of `completed`, `failed` or `canceled`. A retry creates a new attempt (`attempt` increments) starting again at `queued`. `stage` is separate: `planning`, `synthesis`, `rendering`, `validation`, or `null` when no stage applies (for example `queued` or `completed`). `failed` requires an `error` in the `service-error` shape.

**Document ingestion (`POST /v1/documents`, CA-203).** Bearer token required, plus an active account scope. The request is `multipart/form-data` with a `metadata` field (a `source-metadata` JSON object) and a `file` part (the PDF). The caller sends the scope token in the `X-Account-Scope` header; `metadata.account_id` must belong to that scope. The 200 response is `{contract_version, course_id, document_id, source_revision, content_hash, outcome, page_count, chunk_count}`, where `outcome` is `indexed`, `updated` or `unchanged` and `content_hash` is the SHA-256 of the PDF bytes. Identical bytes for the active revision return `unchanged` (the stored `source_revision` is returned) and add no chunks. Reusing a `source_revision` that is already active with different bytes returns `409 revision_conflict`. Failures: `400 invalid_request`, `403 account_scope_inactive` or `account_scope_mismatch`, `413 pdf_too_large` or `pdf_too_many_pages`, `422 pdf_malformed`, `pdf_encrypted` or `pdf_image_only`.

**Source previews (`POST /v1/previews`, CA-303).** Bearer token plus `X-Account-Scope`; the account comes from the scope, never the body. The JSON body is `{contract_version, course_id, question, document_id?}` (no other fields; `question` is 1 to 500 characters and must contain a searchable word). The 200 response is a `preview` (at most 5 excerpts, each at most 600 characters, ranked best first, active revisions only). `expires_at` follows the configurable `preview_ttl_seconds` (default 1800). Expired rows are kept for `preview_retention_seconds` (default 86400) and purged on later preview creation. `422 insufficient_evidence` means no passage matched (nothing is stored). `400 invalid_request` covers bad bodies. Service-side, `previews.resolve_preview(config, account_id, preview_id)` is the CA-403 boundary: it returns an `approved-evidence` body for exactly the displayed excerpts, or `409 preview_refresh_required` (expired, scope invalidated, or a source revision changed) or `404 preview_not_found` (unknown ID or another account's preview, indistinguishable). There is no HTTP route for the resolver.

**Page numbers.** `page` is the 1-based position of the page in the PDF (first page is 1), not the printed page label. Chunks never span pages.

**Account scope endpoint.** `POST /v1/account-scope` (bearer token) takes an `account-scope` body. `activate` stores the scope token in memory. Replacing a scope or establishing one after restart invalidates earlier previews. Repeating activation with the same active token is idempotent. `invalidate` drops the scope and invalidates its previews. Requests with the old token return `403 account_scope_inactive`. Document ingestion checks scope and source-cache state again before publishing.

**Source cache endpoint.** `POST /v1/source-cache` requires the local bearer token and `X-Account-Scope`. The account comes from the scope. Send `{contract_version, action: "clear"}` to remove that account's indexed materials and pending previews and retire the scope. Main activates a fresh scope for later operations. Send `{contract_version, action: "unavailable", course_id, document_id?}` after Brightspace denies or removes a source. It evicts the selected source (or the course when no document ID is supplied) and invalidates previews that rely on it. A successful response is `{contract_version, action}`. An in-flight ingest whose source-cache state changed before publication returns `409 source_cache_changed`. Refresh sources before retrying. Saved videos are managed separately by the library.

## Pending review

Review of these fixtures by A (desktop), B (Brightspace, who must also confirm the client-facing fixture shapes against the CA-102 fixtures) and D (generation) is still pending. Schemas may change in a coordinated PR until that review is done.
