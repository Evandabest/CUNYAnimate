# CA-102 Brightspace client reference

Reviewed [brightspace-mcp at b1ad0c43f22aace09ece2cf8d40b0a8de6db26fe](https://github.com/Evandabest/brightspace-mcp/tree/b1ad0c43f22aace09ece2cf8d40b0a8de6db26fe). Build equivalent read-only functionality inside the app using the documented Valence routes. The pinned tree has no license file or package license declaration. Obtain explicit permission and confirm attribution and redistribution terms before incorporating upstream source. The npm `private` flag governs publication and grants no reuse rights.

## Request trace

All routes are relative to the configured HTTPS Brightspace origin. The upstream defaults are LP 1.49 and LE 1.82. CA-202 should verify which versions CUNY supports.

| App method | Upstream call path and request |
| --- | --- |
| `listCourses()` | `server.ts` tool `get_courses` → `client.ts:getCourses` → GET `/d2l/api/lp/{lp}/enrollments/myenrollments/?orgUnitTypeId=3`. Follow `PagingInfo.Bookmark` when `HasMoreItems` is true. Reject missing or repeated bookmarks and fail after 100 pages without returning partial courses. |
| `listDocuments(courseId)` | `list_course_documents` → `listCourseDocuments` → `getCourseContent` → GET `/d2l/api/le/{le}/{courseId}/content/toc`. Walk nested `Modules` and their `Topics` with a depth limit. The TOC is a single response. Optional metadata lookup uses `getContentTopic` → GET `/d2l/api/le/{le}/{courseId}/content/topics/{topicId}`. |
| `downloadDocument(courseId, documentId, signal)` | `download_document` → `downloadDocument('content_topic', ...)` → `downloadUrl` → GET `/d2l/api/le/{le}/{courseId}/content/topics/{topicId}/file` → `downloads.ts:saveDownload`. Start with file topics. Upstream also accepts direct same-tenant course-scoped file links. Validate that path separately if CA-202 needs it. |

The route and payload references are D2L’s [enrollments documentation](https://docs.valence.desire2learn.com/res/enroll.html) and [course content documentation](https://docs.valence.desire2learn.com/res/content.html). Keep worksheet attachments, grades, classlists, submissions, and unrelated endpoints out of the client surface.

## Modules and desktop packaging

| Source | Behavior and desktop adaptation |
| --- | --- |
| `index.ts`, `server.ts` | The bootstrap builds `new BrightspaceClient(config, fetcher, fileFetcher)` and wires tools to it. Use this composition pattern in Electron main with injected JSON and file transports. The MCP SDK, stdio transport, tool wrappers, and CLI entry point are unnecessary in the app. |
| `config.ts`, `client.ts` | Zod validates environment configuration, response shapes, numeric route IDs, and enrollment paging. Inject a trusted HTTPS origin and API versions through desktop configuration. The client uses Node fetch and abort timeouts, with dedicated file transport. Translate upstream status into typed errors before it is flattened into CLI text. |
| `browser-auth.ts` | `runLogin` launches headed Playwright Chromium, waits for terminal confirmation via `@inquirer/prompts`, captures exact-host state from a Brightspace home page, then checks enrollment access before saving. Replace the TTY interaction with a desktop completion and cancellation flow. Verify the exact origin and a successful enrollment read before saving. Check SSO/MFA, cancellation, and browser cleanup on the pilot OS. |
| `browser-auth.ts` transports | `sessionFetch` uses Playwright's request context for JSON. `sessionDownloadFetch` uses native streaming fetch. Both bind requests to the tenant and avoid following redirects. The browser fallback on certain 401/403 responses uses an undocumented frontend token endpoint with broad scope. Confirm whether the institution permits the browser session integration and whether approved OAuth with narrow read scopes is available. Verify reconnect on expiry. Upstream does not implement registered OAuth code exchange or refresh. |
| `session.ts`, `session-lock.ts` | `readSession`, `saveSession`, and `deleteSession` handle host-bound encrypted state and serialize file operations. Dependencies are Node filesystem and crypto, Zod, and the lazily loaded native `@napi-rs/keyring` binding. Upstream uses macOS Keychain, Windows Credential Manager, or Linux Secret Service. Adapt to an app-private store with OS-backed protection and verify provisioning on the pilot OS. Logout should invalidate in-memory state and pending work, then clear saved state. Upstream local logout does not revoke the institution session. |
| `downloads.ts` | Checks declared length and streamed bytes against 50 MiB, verifies PDF magic in PDF-only mode, hashes bytes, and removes partial files. Adapt to bounded bytes or a cancellable stream for Flask ingestion. Replace the upstream default Downloads directory with app-owned staging if a temporary file is needed. |

The upstream application is ESM and declares Node >=22.13. Check Electron's embedded Node and module packaging, including native keyring binaries by OS and architecture if retained. Upstream uses `playwright` plus a separately installed Chromium. Verify browser distribution, executable location, signing, and OS dependencies if using that approach. An institution-approved system-browser OAuth flow would use its registered callback and could avoid Chromium bundling. TypeScript, `tsx`, and Node typings are development dependencies. The CLI's `@inquirer/prompts` dependency can be left out.

## App boundary and proposed contract

`React renderer → typed preload IPC → Electron main → internal packages/brightspace → Valence`

Electron main constructs one client for the active connection using explicit tenant configuration, an injected credential provider/store, and approved transports. Expose `getConnectionState`, `connect`, `disconnect`, and the three read methods above. Renderer and Flask receive only the data they need. Electron main supplies bounded PDF bytes and source metadata to Flask through the authenticated loopback API.

| Upstream data | Proposed app representation |
| --- | --- |
| Enrollment `OrgUnit.Id`, `Name`, `Code`, `HomeUrl`, `Access.CanAccess` | `courseId` as an opaque string, `title`, nullable `code` and same-tenant `sourceUrl`, and `canAccess`. Follow bookmarks inside the client. A successful empty list remains a success. |
| TOC `TopicId`, `Title`, module titles, `Url`, `LastModifiedDate` | Course-scoped opaque `documentId`, `title`, `modulePath`, validated original `sourceUrl`, optional revision hint. Resolve relative links against the tenant origin. A direct file URL and a lecture viewer link have different purposes. Verify the viewer link in CUNY before presenting it as a lecture link. Treat extension matching as a candidate hint and validate the downloaded file. |
| Download headers and body | Preserve valid `Content-Length` as a size hint and ETag or Last-Modified when present as revision hints. Use counted bytes and SHA-256 of the accepted content for ingestion. Size can be absent in the list view. Preserve the course and topic IDs and original source URL through ingestion. |
| Confirmed expiry, 403, 404 | Propose `session_expired` with a reconnect action for a confirmed authentication failure or login response, `access_denied` for permission denial, and `document_unavailable` for a missing file. Preserve a valid session on a resource-specific denial. |
| Failed pagination, timeout, 429, malformed response | Surface distinct safe error codes or retry guidance as appropriate. Avoid treating transport or pagination failure as an empty list and keep upstream response bodies out of UI errors. |

## Fixtures and handoff

The [synthetic response fixtures](fixtures/ca-102/responses.json) cover two bookmarked enrollment pages, a nested course TOC and PDF response, an empty TOC, expired authentication, and denied and missing file responses. Each case pairs the HTTP exchange with its proposed app outcome. The response bodies intentionally contain only fields needed by the proposed adapter. The PDF is represented by base64-encoded bytes.

From the repository root, run `python3 docs/implementation/wave-01-foundation/fixtures/ca-102/check_fixtures.py` to verify the fixture shapes, bookmark handoff, source metadata, PDF bytes, and distinct failure outcomes.

**CA-103 review requested before the wave merge.** Please confirm the fixture shapes for opaque IDs, connection state and error codes, URLs, nullable download metadata, and account-scoped source ingestion before adopting them into the shared v1 contract.

**CA-202 verification.** Confirm the tenant-supported browser or OAuth flow, HTTPS origin, identity binding across reconnect and account switches, expiry classification, and file routes with an authorized student account. Verify an installed build on the selected pilot OS. Live tenant behavior and packaging are pending. Separately confirm institution authorization, permitted material access and use for the pilot, and upstream reuse rights.
