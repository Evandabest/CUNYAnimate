# Brightspace desktop client

CA-202 implements the read-only enrollment, course TOC, and content-topic file routes from the [CA-102 inventory](../../docs/implementation/wave-01-foundation/CA-102-reuse-notes.md). The behavioral reference is [brightspace-mcp at b1ad0c43f22aace09ece2cf8d40b0a8de6db26fe](https://github.com/Evandabest/brightspace-mcp/tree/b1ad0c43f22aace09ece2cf8d40b0a8de6db26fe). The TypeScript implementation is original and uses the [documented Valence routes](https://docs.valence.desire2learn.com/reference.html).

## Desktop main process

Import `createDesktopBrightspaceClient()` from `@cunyanimate/brightspace/electron` in Electron main and call it after `app.whenReady()`. The authorized smoke command uses this same factory. The desktop client uses the fixed base URL `https://brightspace.cuny.edu/` and defaults to LP 1.49 / LE 1.82. Call `restore()` on startup to verify identity and enrollment access for a saved account, `connect()` for interactive sign-in or reconnect, and `disconnect()` to abort active requests and clear the local session. Connection state and download metadata follow the [v1 contracts](../contracts/README.md). The document listing carries revision hints and source links. A successful download returns PDF bytes and a SHA-256 source revision, ready for bounded ingestion from Electron main.

The CUNY sign-in and MFA pages run in a sandboxed Electron browser window with a dedicated in-memory partition. The app saves only tenant cookies after verifying identity and enrollment access. The file is encrypted via Electron safeStorage and stored in the app profile. Requests stay on the tenant and stop at redirects. This client assumes permitted, cookie-authenticated GET access to the required Valence routes. Confirm that assumption with the institution before using a student account. Tenants that require a bearer token need an approved OAuth integration. Local sign-out clears the app's session. It does not revoke the user's other Brightspace sessions.

The transport accepts content-topic PDFs and has no download size limit unless the caller passes one. File type detection uses the title or URL as a listing hint and checks the PDF signature at download. External resources and other attachment types are outside this client's content scope.

## Verification

Run the fixture tests from the repository root after installing the desktop dependencies.

```sh
npm test --workspace @cunyanimate/brightspace
npm run typecheck
npm run build
```

For an authorized student account on a graphical desktop, run the interactive smoke command after building.

```sh
npm run smoke:brightspace --workspace @cunyanimate/desktop -- \
  --course-id="${APPROVED_COURSE_ID}" --document-id="${APPROVED_TOPIC_ID}"
```

Set `APPROVED_COURSE_ID` and `APPROVED_TOPIC_ID` to the numeric IDs for the approved enrollment and PDF topic. The command opens institution sign-in in an isolated temporary profile. Complete sign-in and MFA there. It checks the enrollment, downloads only the selected PDF into memory, and validates that the source link belongs to the tenant. It reports stage outcomes and error codes, clears the temporary session, and exits. Close the sign-in window to cancel. Set `CUNYANIMATE_BRIGHTSPACE_LP_VERSION` and `CUNYANIMATE_BRIGHTSPACE_LE_VERSION` if tenant administrators confirm different versions. See the [pilot checklist](../../docs/implementation/wave-05-release-candidate/CA-502.md#authorized-smoke) for the installed-app scenarios.

## Session lifetime (CA-705)

- While the app is connected, the client sends an authenticated `GET users/whoami` every 10 minutes (`keepAliveMs`, `0` disables) so Brightspace's idle timeout does not end the session while the app is open.
- Cookies that Brightspace rotates through `Set-Cookie` on API responses are merged into the session (`src/cookies.ts`) and saved to the encrypted snapshot, so a restart restores the current session rather than the original sign-in.
- The app cannot outlast CUNY's absolute session lifetime or a password change. When Brightspace ends the session, the app shows "Sign in again" once; the header also offers "Sign in again" at any time.
