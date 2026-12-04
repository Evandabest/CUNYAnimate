# Wave 03 integration verification

Wave 03 started from the verified Wave 02 implementation at `551e74d0859460a38b87baa6547801315089d375`. The integration branch began merging tickets at `c163e994dcf1889df58ec2ce85456846af71c0f3`, which also includes the Wave 02 handoff. The combined fixture checks ran from a fresh checkout at `859d13db15bc100fac66b824ff009025d31d5b2e` on macOS arm64. Use that implementation SHA for [Wave 04](../wave-04-end-to-end-mvp/README.md).

| Order | Ticket | Integration merge |
| --- | --- | --- |
| 1 | [CA-301](https://github.com/Evandabest/CUNYAnimate/pull/13) | `d4794ce` |
| 2 | [CA-302](https://github.com/Evandabest/CUNYAnimate/pull/11) | `e4284ee` |
| 3 | [CA-303](https://github.com/Evandabest/CUNYAnimate/pull/10) | `99e27a7` |
| 4 | [CA-304](https://github.com/Evandabest/CUNYAnimate/pull/12) | `859d13d` |

All four PRs merged without conflicts, and all four ticket heads are ancestors of the verified SHA. GitHub showed no submitted reviews or automated check runs. Each PR's relevant fixture checks ran against the integration tip before merging.

## Source and service checks

- With Node 24.17.0 and npm 11.11.1, `npm ci --offline`, `npm run typecheck`, `npm run build`, and `npm run smoke` passed. All 11 desktop scenarios passed using the pinned Electron 45.6.1 binary, including saved-session restore, expiry and reconnect, malformed IPC arguments, and late responses after disconnect.
- `npm test --workspace @cunyanimate/brightspace` passed all 7 tests. `npm run test:sync --workspace @cunyanimate/desktop` passed all 6 tests. `npm run sync:fixture --workspace @cunyanimate/desktop` verified new, unchanged, updated, and rejected uploads. The prior active revision remained searchable after rejection.
- The combined check reused the sync fixture harness with the [approved stack excerpt](../../../services/generation/ca204/fixtures/approved_evidence.json) on physical page 3. It synced the PDF through the desktop adapter, requested a document-filtered preview, and used the in-process resolver to approve the displayed excerpts. The account, course, document, revision, origin link, and page matched the source. The OpenAI planner validated a synthetic response and froze both scenes with citations to that exact revision and page. A different account received `404 preview_not_found`. Replacing the source made the original preview return `409 preview_refresh_required`. The preview suite also verified isolation across two courses using the same search terms.
- With Python 3.12.10, `python -m pytest -q services/api/tests services/generation` passed all 165 tests on rerun. The first run hit an intermittent macOS permission error when signaling the renderer process group. From `packages/contracts`, `node --import tsx check.ts` passed all 18 contract fixtures.
- A Wave 02 database with a synthetic indexed PDF upgraded from schema 2 to 3. The new preview route still returned the original document, revision, and page.

## Media check

The merged worker rendered the frozen page 3 storyboard using the [CA-304 toolkit procedure](../../../services/generation/ca304/README.md) with `--storyboard`. Toolkit render and decode took 24.40 seconds. FFplay played the 6.784-second H.264/AAC MP4 through. FFprobe reported 960 × 540 at 30 fps and 203 frames.

The second WebVTT cue starts at 3.183 seconds, matching the measured narration boundary at sample 76,397 of the 24 kHz track. The board clears at frame 95 and the pop drawing appears on frame 96. Comparing both decoded narration clips to the fixture showed no sample offset. The source manifest ties both captions and scenes to the same frozen script and to physical page 3 of the synced revision. Generation tests confirmed that changing the first clip's duration shifts later scenes, cues, and captions. Interrupting the toolkit during frame rendering returned exit 130 and left an empty work directory.

## Wave 04 handoff

- Use the account and revision returned by sync when requesting preview evidence. The preview HTTP response contains excerpts. The in-process resolver provides approved evidence and returns origin links alongside it.
- Keep the frozen script revision, citation IDs, and measured audio timing together when publishing the worker output. The render emits WebVTT as a sidecar.
- Live CUNY sign-in, MFA, and retrieval of an authorized lecture remain pending an authorized account. Live OpenAI and Azure Speech verification remain pending provider credentials. The combined checks used synthetic Brightspace transport, a simulated OpenAI response, and prerecorded narration.
