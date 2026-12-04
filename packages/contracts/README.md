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
| `POST /v1/documents` | CA-203 (called by CA-302) |
| `POST /v1/previews` | CA-303 |
| `POST /v1/jobs`, `GET /v1/jobs/{id}`, cancel, retry | CA-403 (UI in CA-401) |
| `GET/DELETE /v1/videos...` | CA-403 (UI in CA-401) |
| Account scope activate/invalidate | Contract defined here (`account-scope`), used by CA-402 and CA-302 |

CA-103 also ships `GET /v1/fixture/ping`, a protected fixture route that exists only to prove authentication.

## Conventions

**Errors.** The Flask service returns `{"error": {"code": "<stable_snake_code>", "message": "<safe text>", "request_id": "<request ID>"}}`. The schema allows an optional top-level `contract_version` and an optional `error.request_id`. Flask includes the request ID in the response body and the `X-Request-ID` header. Current error codes include `unauthorized`, `not_found`, `method_not_allowed`, and `internal_error`. Error messages exclude course content and paths.

**Authentication.** Protected calls send `Authorization: Bearer <local token>`. Electron main supplies the per-launch token to the service through a private bootstrap channel (CA-301/CA-401); the renderer never sees it.

**Account scope.** After a successful sign-in, Electron main sends `account-scope` with `action: "activate"`, the opaque `account_id` and an opaque `scope_token`. The service treats ingestion, previews, jobs and videos as belonging to that account only. On sign-out, session expiry, account switch or shutdown, Electron main sends `action: "invalidate"` with `account_id` and a `reason`; the service drops the scope and rejects further calls that carry it. Brightspace session material never crosses this boundary.

**Opaque fields.** `account_id`, `course_id`, `document_id`, `preview_id`, `job_id`, `scope_token`, `source_revision`, `revision_hint` and `request_id` are opaque strings. Equality is the only valid operation on them.

**Pinning a source revision.** `source-metadata` requires `source_revision`. Each `preview` excerpt names `document_id`, `source_revision` and `page`. `approved-evidence` copies those excerpts, so generation uses exactly the revision the student saw. If the source changes, the preview is stale and must be recreated.

**Worker artifacts.** The worker writes into a per-job workspace and reports a `worker-output` manifest: `job_id`, then relative POSIX paths (no leading `/`, no `..`) for the `video` (`.mp4`), `captions` (`.vtt` or `.srt`) and `source_metadata` (`.json`), plus durations in seconds. The service validates and moves staged files into the private media directory; paths are never trusted as absolute.

**Job states.** `queued` then `running` then one of `completed`, `failed` or `canceled`. A retry creates a new attempt (`attempt` increments) starting again at `queued`. `stage` is separate: `planning`, `synthesis`, `rendering`, `validation`, or `null` when no stage applies (for example `queued` or `completed`). `failed` requires an `error` in the `service-error` shape.

## Pending review

Review of these fixtures by A (desktop), B (Brightspace, who must also confirm the client-facing fixture shapes against the CA-102 fixtures) and D (generation) is still pending. Schemas may change in a coordinated PR until that review is done.
