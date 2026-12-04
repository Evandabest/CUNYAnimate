# Wave 01 smoke test results

The four Wave 01 branches passed their local foundation checks on December 4, 2026. The fresh checkout was pinned to `4361f71882f51911fa3477d0cb421c8e3c388dc1`, the merged commit on `main` and `integration/mvp` at test time. The subsequent handoff commit contains documentation changes only. The shared contract is `1.0.0` and the SQLite schema is version `1`.

## Results by ticket

| Ticket and owner | Evidence |
| --- | --- |
| [CA-101](CA-101.md) · Desktop · `apps/desktop/` | `npm ci`, type checking, the compiled build, and Electron smoke tests of both development and compiled builds passed. The fixture rendered **Introduction to Computer Science**. The smoke test verified the allowlisted preload method, the absence of Node globals and raw Electron access in the renderer, and a clean exit. [PR #4](https://github.com/Evandabest/CUNYAnimate/pull/4) |
| [CA-102](CA-102.md) · Brightspace · `docs/implementation/wave-01-foundation/fixtures/ca-102/` | The fixture checker passed all six scenarios, including pagination, nested materials and PDF download, empty materials, session expiry, denied access, and a missing file. Poppler opened the synthetic PDF as a one-page document. The pinned upstream tree contains the TypeScript authentication, session, and Valence modules in the inventory. The course listing, table-of-contents, and file routes match the pinned client. The reuse notes recommend implementing the read-only routes inside Electron main and record the questions around upstream reuse and access. [Reuse notes](CA-102-reuse-notes.md) · [PR #1](https://github.com/Evandabest/CUNYAnimate/pull/1) |
| [CA-103](CA-103.md) · Local service · `services/api/` and `packages/contracts/` | `bash scripts/check-ca103.sh` passed **52 Python tests** and **18 TypeScript fixture cases**. Two Flask processes started in sequence on `127.0.0.1` with the same temporary app-data directory. Readiness returned contract `1.0.0` and SQLite schema `1`. Missing and invalid credentials returned `401` with matching request IDs in the response body and header. A valid credential passed and a synthetic database row survived the restart. The live `401` response validated against the service-error schema. [PR #2](https://github.com/Evandabest/CUNYAnimate/pull/2) |
| [CA-104](CA-104.md) · Generation · `services/generation/ca104/` | Two independent workspaces produced decodable H.264/AAC MP4s at **960 × 540**, **30 fps**, **167 frames**, and **5.568 seconds**. Timelines and WebVTT captions matched. The first audio clip measured **1.484 seconds**, and scene two began on frame **45** at **1.500 seconds**. Sampled frames showed the push, the cleared board at the boundary, and the empty stack after the pop. Interrupting a third run returned exit code `130` and preserved the render log, captions, and timeline. No final MP4 was produced by that run. [Render setup](../../../services/generation/ca104/README.md) · [PR #3](https://github.com/Evandabest/CUNYAnimate/pull/3) |

## Toolchain and render measurements

The smoke host was macOS 27.2 arm64. The desktop used Node 24.17.0, npm 11.11.1, and Electron 45.6.1. The Flask service and render runner used Python 3.13.2. The render used Node 22.23.2, npm 10.9.8, Chrome 158.0.8127.108, FFmpeg 8.1.1, and Remotion 4.0.547. Agent Video Toolkit was pinned to `8938de198bd1c733e7db840b473dbf1078ff33c2`.

| Render | Render time | Total wall time | Maximum RSS reported by `time -l` |
| --- | ---: | ---: | ---: |
| First | 22.15 s | 22.45 s | 1.39 GiB |
| Second | 21.22 s | 21.53 s | 1.50 GiB |

The renders used prerecorded synthetic narration and made zero metered provider calls. Provider cost was $0. Toolkit and dependency downloads were part of setup.

## Fixed during the handoff

The contract README previously said every payload included `contract_version`. The shared service-error schema makes that field optional, and both live Flask launches returned schema-valid errors with the field omitted. The README now records that behavior, so consumers can read the existing error responses as defined. [Shared contracts](../../../packages/contracts/README.md)

## Remaining Wave 01 items

- **CA-101 platform decision and smoke coverage.** The team still needs to confirm the initial pilot OS and record its architecture and toolchain. Windows 11 x64 is the documented development target and still needs a smoke run if retained. This run covered macOS arm64. [Desktop setup](../../../README.md)
- **CA-102 and CA-103 contract review.** A, B, and D still need to record their producer and consumer fixture reviews, including B and C agreeing on opaque IDs, error codes, source links and revisions, optional metadata, and account scope across the two fixture sets. The shared contract README marks these reviews as pending, and the merged PRs contain no submitted review records. [Brightspace reuse notes](CA-102-reuse-notes.md) · [Shared contracts](../../../packages/contracts/README.md)
- **CA-104 live Azure Speech proof.** The local render passed with prerecorded audio. Azure Speech credentials were unavailable. When authorized credentials are available, run the documented synthetic Azure smoke and compare a returned word offset against the WAV playback. [Azure smoke procedure](../../../services/generation/ca104/README.md#optional-azure-speech-smoke)
