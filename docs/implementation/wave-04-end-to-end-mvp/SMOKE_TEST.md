# Wave 04 integration verification

The Wave 04 ticket merges are complete at `0280791d05e60e5bc25ef420d2abb16aae5907c7`. This commit is the fixture-tested baseline. The full desktop generation and playback exit check is open.

| Order | Ticket | Integration merge |
| --- | --- | --- |
| 1 | [CA-401](https://github.com/Evandabest/CUNYAnimate/pull/17) | `220e06a` |
| 2 | [CA-402](https://github.com/Evandabest/CUNYAnimate/pull/18) | `a691a04` |
| 3 | [CA-403](https://github.com/Evandabest/CUNYAnimate/pull/16) | `153bceb` |
| 4 | [CA-404](https://github.com/Evandabest/CUNYAnimate/pull/15) | `0280791` |

## Verified on macOS arm64

- Node 24.17.0 and npm 11.11.1. The clean dependency install, desktop typecheck and build, 11 desktop sync and session tests, and 7 Brightspace client tests passed. The loopback fixture synced a synthetic PDF and confirmed the returned revision, physical page, stale revision rejection, and revoked-scope response.
- Electron 45.6.1 passed all 13 fresh-profile smoke scenarios, including source approval, stale preview, session expiry, and connection restore.
- Python 3.12.10. Running `python -m pytest -q services/api/tests services/generation` passed 231 tests. Running `node --import tsx check.ts` in `packages/contracts` passed all 18 fixtures.
- The schema 3-to-4 upgrade preserved a synthetic indexed stack PDF. The job and library tests used an injected fixture worker to verify page-3 provenance, durable state and media across restart, deletion, exclusive claims, cancellation, and cleanup after interrupted publication. The source lifecycle tests covered active sync during account switching. Clearing the source cache cancels unfinished jobs and preserves saved videos.
- The toolkit rendered the frozen Wave 03 page-3 stack lesson independently of Flask with prerecorded narration. The render took 25.35 seconds. FFprobe reported a 6.784-second H.264/AAC MP4 at 960 × 540 with 203 frames. The WebVTT cue boundary was 3.183 seconds and the source manifest retained the original revision and page. Worker tests covered malformed output, stalled rendering, and separate script and voice failures.

## Open for Wave 05

- Connect desktop approval, job progress and recovery, and scoped library playback and deletion to Flask. The current desktop shows `generation_unavailable` after live approval. Connect the worker to the production job manager and adapt its validated artifacts to the `worker-output` contract. The default job worker reports `worker_unavailable`.
- Repeat the full fresh-profile and upgraded-profile journey once those connections are in place. Include keyboard playback and captions, stale sources, cancellation, interrupted publication, and account switching during a job. An interrupted job reports `job_interrupted` and needs fresh source approval after restart.
- Run one Flask service instance per profile. Startup reconciliation treats work left by another service process as interrupted.
- Live Brightspace, OpenAI, and Azure Speech were outside the fixture run. Record those results separately when authorized access and credentials are available.

[Wave 05 handoff](../wave-05-release-candidate/README.md)
