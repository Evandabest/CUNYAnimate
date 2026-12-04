# Wave 02 integration verification

Wave 02 started from `6d23783e574ad5f04ff38b341d2595cd0bedd693`. The combined fixture checks passed from a fresh checkout at `551e74d0859460a38b87baa6547801315089d375`, the implementation base for [Wave 03](../wave-03-grounding-and-rendering/README.md). The verification host used macOS arm64, Node 24.17.0, npm 11.11.1, and Python 3.12.10.

| Order | Ticket | Integration merge |
| --- | --- | --- |
| 1 | [CA-201](https://github.com/Evandabest/CUNYAnimate/pull/6) | `a58e586` |
| 2 | [CA-202](https://github.com/Evandabest/CUNYAnimate/pull/8) | `5870a69` |
| 3 | [CA-203](https://github.com/Evandabest/CUNYAnimate/pull/7) | `f27acf8` |
| 4 | [CA-204](https://github.com/Evandabest/CUNYAnimate/pull/5) | `551e74d` |

CA-201 and CA-202 both edited Electron startup and the smoke runner. The resolution preserves the nine desktop fixture scenarios and the separate interactive Brightspace smoke command. Both use temporary profiles for smoke runs. Brightspace sign-in and session storage run in Electron main. The interactive command reports operation outcomes and error codes.

## Fixture results

- `npm ci`, `npm run typecheck`, `npm run build`, and `npm run smoke` passed. The nine Electron scenarios include keyboard-only submission, an empty course, unavailable material, expired and denied sessions, and course switching during a delayed request.
- `npm test --workspace @cunyanimate/brightspace` passed all seven tests under both standalone Node and Electron's Node runtime. The suite checks enrollment pagination, opaque identifiers, denied downloads, expired sessions, and session cleanup. The CA-102 reference checker passed all six cases.
- `bash scripts/check-ca203.sh` passed 80 Flask and ingestion tests and 18 contract fixtures. The tests cover duplicate bytes, revision replacement, rollback, and distinct failures for oversized, corrupt, encrypted, and image-only PDFs.
- `python -m pytest -q services/api/tests services/generation/ca204/tests` passed all 116 tests. All six planner CLI fixture scenarios returned the expected frozen result or structured error. The planner suite also checks rejection of unresolved narration cues.
- A database created with the Wave 01 migration upgraded from schema 1 to 2 and preserved an existing row. A synthetic ingestion-to-planner check preserved the opaque document ID and revision in the frozen storyboard citation. The citation used physical PDF page 3 even though an earlier page displayed “Page 19.”

## Wave 03 handoff

- Keep course, document, and revision IDs opaque. Preserve the distinction between an empty course, `session_expired`, and `access_denied`. The live client returns PDF-only documents. The workspace adapter also needs to supply the renderer's `supported` flag.
- Activate the account scope before uploading PDF bytes. The service accepts multipart `metadata` and `file` with `X-Account-Scope`. Reactivate scopes after a service restart.
- Preserve one-based physical PDF page positions and the active source revision in approved evidence. Identical bytes return the stored revision. Different bytes under the same revision ID return `revision_conflict`. Carry the frozen `script_revision` and cue order into the TTS and timing manifests.
- Live CUNY sign-in, MFA, and retrieval of a permitted PDF are pending an authorized account. Live OpenAI verification is pending development API credentials and a configured model. GitHub showed no submitted review records for the four PRs at integration time.
