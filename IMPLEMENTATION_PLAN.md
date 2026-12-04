# CUNYAnimate Implementation Plan

This plan takes [the product vision](PROJECT_VISION.md) from an empty repository to a pilot-ready desktop app and a CUNY pilot readout. The end-to-end target is a student signing in through CUNY, selecting a Brightspace lecture, reviewing the proposed sources, and generating a captioned video they can replay or delete. The first supported format is a searchable PDF, and the target lesson length is one to three minutes.

## How to run the plan

- Assign one person to each lane. **A** owns the desktop experience, **B** owns Brightspace and source access, **C** owns the local service and persistence, and **D** owns lesson generation and media. These are ownership defaults for the four contributors.
- Start all four tickets in a wave from the same verified integration commit. The `Depends on` field lists direct prerequisites. Every dependency points to an earlier wave, and the listed wave order is a valid topological order. Use fixtures and agreed interfaces for parallel work. Apply the milestone exit check after all four tickets are integrated.
- Each wave README gives the execution sequence and names the shared inputs, parallel work, and combined checks. Each ticket lists numbered implementation steps and acceptance criteria. Use those criteria to prepare PR evidence and keep the milestone open if its exit check fails.
- Integrate and verify each wave using the [branch integration and release guide](MERGE_GUIDE.md). Keep `main` as the release branch and make the final merge after the release gate.

| Wave | Milestone | A · Desktop | B · Brightspace | C · Local service | D · Generation |
| --- | --- | --- | --- | --- | --- |
| [1](docs/implementation/wave-01-foundation/README.md) | Establish the development baseline | [CA-101](docs/implementation/wave-01-foundation/CA-101.md) | [CA-102](docs/implementation/wave-01-foundation/CA-102.md) | [CA-103](docs/implementation/wave-01-foundation/CA-103.md) | [CA-104](docs/implementation/wave-01-foundation/CA-104.md) |
| [2](docs/implementation/wave-02-core-components/README.md) | Build the core components | [CA-201](docs/implementation/wave-02-core-components/CA-201.md) | [CA-202](docs/implementation/wave-02-core-components/CA-202.md) | [CA-203](docs/implementation/wave-02-core-components/CA-203.md) | [CA-204](docs/implementation/wave-02-core-components/CA-204.md) |
| [3](docs/implementation/wave-03-grounding-and-rendering/README.md) | Prove source grounding and rendering | [CA-301](docs/implementation/wave-03-grounding-and-rendering/CA-301.md) | [CA-302](docs/implementation/wave-03-grounding-and-rendering/CA-302.md) | [CA-303](docs/implementation/wave-03-grounding-and-rendering/CA-303.md) | [CA-304](docs/implementation/wave-03-grounding-and-rendering/CA-304.md) |
| [4](docs/implementation/wave-04-end-to-end-mvp/README.md) | Deliver the end-to-end MVP | [CA-401](docs/implementation/wave-04-end-to-end-mvp/CA-401.md) | [CA-402](docs/implementation/wave-04-end-to-end-mvp/CA-402.md) | [CA-403](docs/implementation/wave-04-end-to-end-mvp/CA-403.md) | [CA-404](docs/implementation/wave-04-end-to-end-mvp/CA-404.md) |
| [5](docs/implementation/wave-05-release-candidate/README.md) | Qualify a release candidate | [CA-501](docs/implementation/wave-05-release-candidate/CA-501.md) | [CA-502](docs/implementation/wave-05-release-candidate/CA-502.md) | [CA-503](docs/implementation/wave-05-release-candidate/CA-503.md) | [CA-504](docs/implementation/wave-05-release-candidate/CA-504.md) |
| [6](docs/implementation/wave-06-pilot/README.md) | Run and evaluate the pilot | [CA-601](docs/implementation/wave-06-pilot/CA-601.md) | [CA-602](docs/implementation/wave-06-pilot/CA-602.md) | [CA-603](docs/implementation/wave-06-pilot/CA-603.md) | [CA-604](docs/implementation/wave-06-pilot/CA-604.md) |

## Interfaces and ownership

The initial repository layout is proposed here so contributors can work independently. Wave 1 records any refinements in the repository before Wave 2 branches start.

| Path | Owner | Boundary |
| --- | --- | --- |
| `apps/desktop/` | A | Electron main process, preload API, React UI, installer, and lifecycle of local processes. |
| `packages/brightspace/` | B | Internal TypeScript code reused from the upstream authentication, session, and Brightspace API client. Electron main imports this package and calls the Valence REST APIs directly. The package exposes read-only course listing, document listing, and document download to the app. |
| `services/api/` and `packages/contracts/` | C | Flask routes, authenticated loopback transport, SQLite migrations, ingestion, retrieval, persistent jobs, and versioned contracts and fixtures. The desktop main process supplies bounded PDF bytes and source metadata to Flask. Brightspace session material stays on the Electron side. |
| `services/generation/` | D | OpenAI script and storyboard, Microsoft TTS narration, audio-derived timing and captions, Agent Video Toolkit rendering, and output validation. The worker receives only the approved evidence and writes artifacts to a per-job workspace. |

Agree on these contracts in CA-103 with review from the runtime owners. Use fixtures when implementing consumers and use the same fixtures to check providers. Update the contract and its dependent fixtures in one coordinated PR if a change will break consumers.

| Contract | Boundary to pin in Wave 1 |
| --- | --- |
| Desktop and Brightspace | Connection state, app-managed sign-out, opaque account/course/document IDs, source links, and errors for expired sessions or unavailable materials. |
| Desktop and Flask | Auth bootstrap outside the renderer, account-scoped ingestion, source preview, job creation/status/cancel/retry, video library, and deletion. Agree on a stable error format and a way to correlate a request with a job without logging course content. |
| Retrieval and generation | An expiring preview tied to the account, question, course, document revisions, and page references. Generation receives a snapshot of the evidence the student approved. |
| Generation and media | Script version, typed scene data, source IDs, audio and timing inputs, progress stages, cancellation, and a validated manifest for MP4, captions, and source metadata. SQLite stores IDs, status, and paths. The app’s private media directory stores files. |

## Implementation sequence

1. Run [Wave 01](docs/implementation/wave-01-foundation/README.md) to create the standalone app and service, record the Brightspace reuse path, and agree on versioned interfaces. Keep the fixture health checks usable from a fresh clone.
2. Run [Wave 02](docs/implementation/wave-02-core-components/README.md) to build course selection, direct Brightspace access, PDF ingestion, and storyboard planning. Check each against the v1 fixtures before connecting the components.
3. Run [Wave 03](docs/implementation/wave-03-grounding-and-rendering/README.md) to prove the course path from sign-in through source preview and the media path from storyboard through MP4. Keep the fixed storyboard render as a repeatable fixture for later tests.
4. Run [Wave 04](docs/implementation/wave-04-end-to-end-mvp/README.md) to connect source approval, job orchestration, rendering, and the video library. Verify success, cancellation, restart recovery, and account isolation on the merged app.
5. Run [Wave 05](docs/implementation/wave-05-release-candidate/README.md) to package the installer, verify it on the pilot OS, and record performance, quality, and authorization evidence for the exact candidate.
6. Run [Wave 06](docs/implementation/wave-06-pilot/README.md) using the approved installer. Review the pilot findings against the release criteria and follow the [final merge procedure](MERGE_GUIDE.md#final-merge-into-main) after resolving release blockers.

### Local API starting point

The paths below are proposed names for CA-103 to version and confirm. Course listing and document listing use the TypeScript client in Electron main. Flask receives only the data needed by each local operation. The renderer calls explicit preload methods for these operations.

| Operation | Request and result |
| --- | --- |
| `GET /v1/health` | Return service readiness and contract version. Keep private paths and account data out of the response. |
| `POST /v1/documents` | Receive a bounded PDF and source metadata in the active account scope. Return the document revision and an ingestion outcome. |
| `POST /v1/previews` | Receive a course ID, optional document ID, and question. Return excerpts with source references and a preview ID, or an actionable empty or stale state. |
| `POST /v1/jobs` | Accept an approved preview ID and return a job ID. Resolve evidence on the service side. |
| `GET /v1/jobs/{id}`, `POST /v1/jobs/{id}/cancel`, `POST /v1/jobs/{id}/retry` | Report persisted state and stage, request cancellation, or create a new attempt from the original approved evidence when still valid. |
| `GET /v1/videos`, `GET /v1/videos/{id}`, `DELETE /v1/videos/{id}` | List, retrieve, and delete validated videos for the active account. Resolve media by video ID within the private media directory. |

Use a small set of persisted states such as `queued`, `running`, `completed`, `failed`, and `canceled`, with a separate progress stage for planning, synthesis, rendering, and validation. Decide the account activation and invalidation contract with the Electron and Brightspace owners. Keep error codes stable across the service, preload bridge, and UI.

### Script to synchronized video

1. Resolve the approved evidence and use OpenAI Structured Outputs to create one script and typed storyboard. Validate the scene and source IDs and freeze that version before requesting narration. [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
2. Synthesize the finished narration with Microsoft Azure Speech TTS. Save a clip per scene and capture speech offsets when available. Use the resulting audio durations as the timing source for scene boundaries, visual cues, and captions. [Microsoft speech synthesis](https://learn.microsoft.com/azure/ai-services/speech-service/how-to-speech-synthesis?pivots=programming-language-python)
3. Render the audio-derived timeline using the pinned Agent Video Toolkit template. Check the final MP4 and timed captions against the audio and preserve links to the approved sources. The automated path uses a fixed script, local fixture audio, and the same toolkit render entry point. [Agent Video Toolkit workflow](https://github.com/digitalsamba/agent-video-toolkit#video-workflow)

## MVP completion

Merge the tested candidate after the milestone checks pass and any blocking issues are resolved. If the team explicitly decides to ship a pre-pilot build while approval is pending, record that release decision and keep the pilot milestone open. Evaluate PPTX, OCR, embeddings, additional operating systems, and hosted rendering using the pilot findings before scheduling them into a later release.
