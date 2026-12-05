# CUNYAnimate Product Requirements Document

## 1. Short Description of Project

CUNYAnimate helps CUNY students review difficult lecture concepts by turning a question about their own Brightspace materials into a short, narrated animation. Lecture slides often show the final result and leave out the steps an instructor explained in class. General tutorials may also use different notation or examples. A student chooses a lecture, asks a question, and gets a captioned walkthrough with a worked example and references to the original pages. The animation makes the intermediate steps visible, and the references let the student check the explanation against their course.

### Explain How the Project Aligns With Your Track and Theme

CUNYAnimate fits **[Official track name]** by using AI to help students study material from their own classes. It brings **[Official theme]** into the study experience by turning a static lecture into a visual walkthrough students can pause, replay, and verify against their instructor’s materials. The hackathon demo will show a student going from one confusing concept to a concrete explanation they can follow at their own pace.

### What Tools Will You Use to Build Your Project?

| Tool | What we will use it for |
| --- | --- |
| Electron, React, and TypeScript | Build the desktop interface for course selection, question entry, source review, and video playback. |
| Brightspace Valence REST API | Retrieve enrolled courses and permitted lecture PDFs using our existing TypeScript client code. |
| Python, Flask, and SQLite FTS5 | Index PDF text by page, retrieve relevant passages, and coordinate the generation job. |
| OpenAI API | Turn the student’s question and selected course excerpts into a structured script and storyboard with source references. |
| Microsoft Azure Speech TTS | Generate narration from the validated script and capture timing for the visuals and captions. |
| Agent Video Toolkit | Render the animation against the finished audio and export a playable MP4. |

## 2. User Journey

**Primary user.** A CUNY student reviewing a difficult lecture concept needs a tool to turn a question about their lecture into a captioned, source-linked animation in order to understand the steps they missed and check them against the course material.

1. The student signs in through CUNY Brightspace and selects a course and a searchable lecture PDF.
2. The student types a question such as “How does a stack change when a pushdown automaton reads a symbol?”
3. The app shows the relevant lecture excerpts and page numbers. The student reviews them and starts generation.
4. The student watches the captioned animation, sees the stack change at the corresponding point in the narration, and opens the cited page to check the explanation.

## 3. Finalized Minimal Viable Product Feature List

**Saturday P0 goal.** Demonstrate one complete flow in the desktop app using one course, one searchable PDF, and one focused question. The output is a short playable video with synchronized narration, captions, one worked example, and accurate page references.

### Function 1 — Desktop experience

#### Feature 1 — Select a lecture, ask a question, and review sources

- **Description** The student selects a course and lecture, enters a question, and sees the source excerpts before starting generation.
- **Who is responsible** [Teammate A name] · Desktop UI
- **How we will build it** Use the Electron and React course workspace for selection and question entry. Display the Flask preview with the lecture title, excerpts, and page numbers. Pass the approved preview ID to generation.
- **Status** In progress. Course selection and question entry have fixture coverage. The complete preview-to-generation flow is pending demo verification.

#### Feature 2 — Play the generated video

- **Description** The student can see whether generation succeeded, play or pause the video, toggle captions, and find the cited lecture page.
- **Who is responsible** [Teammate A name] · Desktop UI
- **How we will build it** Show generating, ready, and error states. Load the MP4, caption track, and source references returned by the local service in the desktop player.
- **Status** Pending end-to-end desktop verification.

### Function 2 — Course access and source retrieval

#### Feature 1 — Retrieve one Brightspace lecture PDF

- **Description** The student signs in through CUNY and selects a lecture PDF they are already allowed to access.
- **Who is responsible** [Teammate B name] · Brightspace integration
- **How we will build it** Reuse the TypeScript authentication, session, and Brightspace API client. List courses and retrieve the selected PDF through the read-only API. Pass the file and its source metadata to Flask.
- **Status** Tested with fixtures. Live sign-in and download are pending verification with an authorized CUNY account.

#### Feature 2 — Find the relevant pages and start a job

- **Description** The app finds passages relevant to the student’s question and uses the exact passages they approve to start a video job.
- **Who is responsible** [Teammate C name] · Local API and retrieval
- **How we will build it** Extract PDF text by page and search it with SQLite FTS5. Return a preview with page references, then use that preview as the input to the generation job. Show a clear message if the lecture does not contain enough relevant material.
- **Status** In progress. PDF indexing and source previews passed fixture checks. The full desktop job flow is pending verification.

### Function 3 — Video generation

#### Feature 1 — Generate a source-grounded script

- **Description** The app writes a short explanation with one worked example, narration, and a visual plan for each scene.
- **Who is responsible** [Teammate D name] · Generation and media
- **How we will build it** Send the question and approved excerpts to the OpenAI API. Validate the storyboard and make sure every citation points to an approved source before sending the script to speech synthesis.
- **Status** Tested with a simulated OpenAI response. A live run is pending verification.

#### Feature 2 — Generate narration and render the synchronized animation

- **Description** The app turns the finished script into a captioned MP4 whose visuals follow the narration.
- **Who is responsible** [Teammate D name] · Generation and media
- **How we will build it** Synthesize the narration with Microsoft Azure Speech TTS first. Measure the resulting audio and use its timing to align scene changes and caption cues. Pass the completed audio and timeline to Agent Video Toolkit to render the MP4.
- **Status** Synchronized video and captions verified with prerecorded narration. Live Microsoft TTS and the full desktop flow are pending verification.

### Saturday Demo Check

- [ ] Generate one video from a selected lecture question and play it in the desktop app.
- [ ] Check that the worked example is correct, the captions and visuals align with speech, and the cited pages support the explanation.
- [ ] Demonstrate a clear recovery message for an unavailable source or a generation failure.

Prepare a synthetic lecture fixture as a demo backup if authorized Brightspace access is unavailable. Label which parts of the demo use fixtures.

### Stretch Features

- **P1.** Save and replay videos in a local course library and retry a failed generation from the app.
- **P2.** Support additional lecture formats such as PPTX and improve source search across multiple lectures.
