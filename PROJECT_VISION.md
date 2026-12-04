# CUNYAnimate Project Vision and Plan

## Product vision

CUNYAnimate is a desktop study app that turns a CUNY student’s question into a short, narrated animation based on their Brightspace course materials. A student selects a course, asks about a concept, and gets a visual walkthrough they can pause, replay, and check against the original lecture.

Lecture slides often capture the result of a derivation, algorithm, or worked example while leaving out the steps an instructor explained in class. A general tutorial may teach the same idea with different notation or assumptions. CUNYAnimate fills in those steps using the course’s terminology, examples, and conventions wherever the source material supports them. Its first audience is CUNY students reviewing concepts that benefit from seeing a process unfold, such as a stack changing during an automata transition or a variable changing through a loop.

## Student experience

1. Open the desktop app and connect through CUNY’s browser sign-in and MFA.
2. Choose an enrolled course, optionally select a lecture or slide deck, and ask one focused question.
3. Review the suggested pages or slides before starting generation. If the available material is too thin to support an answer, choose another source or narrow the question.
4. Follow progress while the app creates a video. Watch the result with synchronized captions and references that identify the lecture file and page or slide, with a link to Brightspace where available.
5. Revisit the video in a private, local library organized by course and topic. Retry a failed job, generate a new version, or delete a saved video.

For example, a student might ask how to convert a context-free grammar into a pushdown automaton using their lecture slides. The video would work through the lecture’s notation, animate the stack as it applies a production and consumes input, and point back to the slides used for the construction.

## First release scope

- **Course access.** Read-only access to enrolled courses and learning materials. The core flow retrieves supported files directly from Brightspace without a manual upload.
- **Source coverage.** Start with searchable PDFs, including slide decks exported to PDF. Add native PPTX if extraction preserves slide numbering and yields usable text. Defer OCR and image-only slide interpretation until the team can evaluate their accuracy.
- **Lesson generation.** Aim for one concept and one worked example in roughly one to three minutes. Start with a small set of reusable visual patterns for labeled diagrams, state changes, and step-by-step examples. Use the same storyboard to drive animation, narration, captions, and citations.
- **Playback and recovery.** Provide keyboard-accessible playback, captions, generation status, actionable errors, and a local library with replay, regeneration, and deletion.

The first release focuses on personal concept review. Mobile apps, other institutions, shared libraries, assignment submission, grade prediction, and autonomous exam answering are outside the first release.

## Proposed architecture

| Component | Responsibility |
| --- | --- |
| Electron desktop app with React and TypeScript | Launch browser sign-in, manage local processes, show courses and sources, track jobs, and play saved videos. |
| Brightspace API integration | Reuse the existing TypeScript authentication, session, and API client code as an internal part of CUNYAnimate. Call Brightspace’s Valence REST APIs directly for enrolled courses and authorized document retrieval. [Upstream TypeScript source](https://github.com/Evandabest/brightspace-mcp/tree/main/src) |
| Flask service | Serve an authenticated loopback API, index course material, retrieve evidence, validate storyboards, and manage job state. Return a job ID immediately so the app can report progress. |
| Background generation worker | Use the OpenAI API to write the lesson script and storyboard, Microsoft Azure Speech TTS to synthesize narration, and Agent Video Toolkit to render visuals against the recorded speech. Flask orchestrates the stages in an isolated workspace. [Agent Video Toolkit](https://github.com/digitalsamba/agent-video-toolkit) |
| SQLite and local media storage | Store course and document metadata, indexed passages, job status, source references, and media paths in SQLite. Keep generated MP4s and caption files in a private media directory. |

Start with local application services, indexing, and storage. Test rendering on the first supported desktop platform before selecting a deployment model. If generation uses a cloud provider, disclose which data will leave the device and obtain consent before sending it.

### From course material to video

1. Extract text and stable page or slide identifiers from supported files. Use file hashes to avoid reprocessing unchanged material. Index passages with SQLite FTS5 and restrict each search to the selected course and, when supplied, the selected material.
2. Ask OpenAI for a structured script and storyboard based on the approved passages. Each scene specifies a teaching step, a visual, narration, and source references. Validate that the references resolve before synthesizing narration. Surface gaps or conflicts when the available sources cannot support a reliable explanation. [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
3. Send the validated narration text to Microsoft TTS. Use the generated audio durations and speech offsets to build the scene timeline and caption cues. [Microsoft speech synthesis](https://learn.microsoft.com/azure/ai-services/speech-service/how-to-speech-synthesis?pivots=programming-language-python)
4. Render an MP4 with Agent Video Toolkit using the finished audio and its timeline. Check playback, synchronization, captions, and source references before publishing. Preserve job status across restarts and support cancellation and retry without leaving incomplete videos in the library. [Agent Video Toolkit workflow](https://github.com/digitalsamba/agent-video-toolkit#video-workflow)

## Delivery milestones

| Milestone | Exit criterion |
| --- | --- |
| 1. Prove Brightspace access | Integrate the reused TypeScript code and verify that the app can finish browser sign-in, list courses through the Brightspace API, and fetch and parse a permitted PDF. Confirm that an expired session can be reconnected and a document can be traced back to its lecture. |
| 2. Prove course grounding | A representative set of student questions returns relevant passages with exact page or slide references. A human reviewer can verify the storyboard against those sources. Include cases with insufficient material and overlapping topics across courses. |
| 3. Render a complete lesson | Synthesize narration from a validated script, then use the recorded speech to render one captioned Agent Video Toolkit lesson. Verify the worked example, playback, timing, source links, render time, and cost. |
| 4. Package the desktop MVP | A student can complete the full flow on a clean install, then replay and delete the video. Verify recovery from an expired session, an unsupported file, and an interrupted render. |
| 5. Run a CUNY pilot | Invite consenting students once distribution and material-use permissions are confirmed. Review the quality of lessons and the reliability of generation before expanding the pilot. |

## Privacy and source handling

- Keep passwords and MFA entry on the institution’s sign-in page. Protect Brightspace sessions with OS-backed storage or restrictive file permissions, and clear the saved session at logout.
- Limit collection to the course materials needed for study. Exclude grades, classlists, and submissions from the MVP. Let students clear cached course materials and delete generated media.
- Treat retrieved course text as untrusted input. Keep credentials out of generation jobs, validate storyboard fields, and run rendering with restricted file access, limited network access, and time and resource limits.
- Confirm CUNY and Brightspace permissions, instructor content rights, privacy obligations, and toolkit redistribution terms before distribution. Present CUNYAnimate as an independent project.

## Pilot success measures

The pilot succeeds at the product level when a signed-in student can select a lecture, ask a concept question, and get a playable explanation whose main claims they can verify against the course material, without uploading a file. Review results using four measures.

| Measure | What to check |
| --- | --- |
| Source accuracy | Sample videos and check that cited pages or slides support the associated claims. Review the correctness of notation and worked steps separately from whether the references resolve. |
| Student usefulness | Ask whether the video clarified the concept and whether the student would use it again. Record where the explanation was confusing or differed from the lecture. |
| Reliability and latency | Measure completion rate, time from generation request to playable video, and the stages where failures cluster. |
| Cost | Record model, voice, and rendering cost per completed video, including the cost of failed attempts and retries. |

Set release thresholds after gathering a baseline from the first end-to-end renders. Keep the initial pilot narrow enough to review lesson quality by hand.

## Open decisions

- Which operating system should ship first, and what hardware should the installer support?
- Can local rendering meet the pilot’s performance targets, or does hosted rendering justify the additional cost and data handling?
- Which OpenAI model and Microsoft voice fit the pilot’s quality, retention, and cost requirements? Who funds generation, and what is the per-video budget?
- Does keyword retrieval cover the pilot questions well enough, or would embeddings improve source coverage enough to justify the added complexity?
- How will CUNY eligibility be verified, and what naming or branding terms apply before public distribution?
