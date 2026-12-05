# CUNYAnimate

CUNYAnimate is a desktop study app for CUNY students. It turns Brightspace lecture PDFs into narrated lessons with captions and page citations, then generates study notes and quizzes from the same sources.

## Use the course workspace

1. Choose **Sign in to Brightspace** and complete sign-in and MFA in the Brightspace window. The app verifies its saved session on launch and checks it about every 10 minutes while connected. If it expires, use **Sign in again** in the app or under **Account**. **Disconnect** clears the saved session. See the [Brightspace setup and access requirements](packages/brightspace/README.md).
2. Open a current course from **Your courses**. Use the filter to see archived courses and the header dropdown to switch courses. The list puts courses with a course code ahead of trainings. **Manage** contains **Refresh courses** and **Clear cached materials**.
3. In **Materials**, download and index individual lecture PDFs or all eligible PDFs. In **Ask**, select a lecture or **Entire course** to search the PDFs already indexed for that course. Questions can be up to 20,000 characters after trimming.
4. Choose **Review sources** to see the matching passages and their physical PDF page numbers. **Approve and generate lesson** starts the job. The progress bar shows its status, with controls to cancel or retry. Lessons use a consistent storyboard format with board text fitted inside its boxes and labels placed clear of arrows.
5. In **Lessons**, play a saved lesson with captions and sources that follow the current scene. Select a scene to seek to it, or open a citation to view the lecture PDF at that page. You can rename a lesson or regenerate it from its saved question, with a fresh source review.
6. Open **Notes** or **Quiz** within a lesson. The notes include a summary, cited key points, diagrams, and a worked example. Switch between **Typeset** and **Text**, use **Copy notes** for Markdown or **Copy LaTeX** for the typeset source. Use **Rewrite notes** to update older notes. The quiz has five multiple-choice questions with feedback and source citations.

## Run the live app on macOS

Use Node.js **24.17.0**, npm **11.11.1**, Python 3.10 or later, Google Chrome or Chromium, and Homebrew. Electron is pinned in the workspace lockfile. From the repository root, install the desktop and service dependencies.

```sh
npm ci
python3 -m venv services/api/.venv
services/api/.venv/bin/python -m pip install -r services/api/requirements-dev.txt \
  -r services/generation/ca504/requirements-live.txt
brew install ffmpeg tectonic
services/api/.venv/bin/python -m services.generation.latex
```

The LaTeX command downloads the packages and fonts once. After that, Tectonic compiles notes offline in a macOS sandbox. If you use a custom cache, set `TECTONIC_CACHE_DIR` for both the warm-up and the API. To warm up a custom Tectonic binary, pass its executable path as the final argument to the warm-up command.

Copy `.env.example` to `.env` on a fresh checkout. Fill in `OPENAI_API_KEY` and `OPENAI_MODEL` using a model that supports Structured Outputs in the Responses API. In that same file, add a local API token generated with `openssl rand -hex 32` as `CUNYANIMATE_LOCAL_TOKEN`. The file is gitignored. Start the service from the repository root.

```sh
set -a
. ./.env
set +a
export CUNYANIMATE_WORKER=live
export CUNYANIMATE_SPEECH=edge
export CUNYANIMATE_RENDERER=frames
export CUNYANIMATE_LESSONS_DIR="$PWD/lessons"
cd services/api
.venv/bin/python -m cunyanimate_api
```

The service should report `worker: live; notes and quizzes: on`. It binds to `http://127.0.0.1:8750` by default and applies migrations 0005–0008 on startup as needed. In a separate terminal at the repository root, start Electron with the same local token.

```sh
CUNYANIMATE_LOCAL_TOKEN='<same local token>' npm run dev
```

Pass only the local token to Electron. If you change the API port, set `CUNYANIMATE_LOCAL_ORIGIN` in the desktop terminal to the matching loopback origin.

| API setting | Purpose |
| --- | --- |
| `CUNYANIMATE_WORKER=live` | Enables live lesson generation. |
| `CUNYANIMATE_SPEECH=edge\|local` | `edge` uses Microsoft Edge Read Aloud and requires internet access. `local` uses the macOS Samantha voice. |
| `CUNYANIMATE_RENDERER=frames\|hyperframes\|toolkit` | `frames` is the default. See the [local HyperFrames setup](services/generation/ca304/README.md#hyperframes-on-macos) for the optional frame-by-frame renderer. For `toolkit`, use the [pinned toolkit checkout](services/generation/ca304/README.md#local-fixture) and set `CUNYANIMATE_TOOLKIT`. |
| `CUNYANIMATE_BROWSER` | Path to the Chrome or Chromium executable if Chrome is installed outside its standard macOS location. |
| `CUNYANIMATE_LESSONS_DIR` | Optional directory for copies of completed lesson media and metadata. The example uses the repo's gitignored `lessons/` folder. The in-app library uses the API's app-data directory. |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | Used by the API for lesson planning, notes, and quizzes. The API sends approved excerpts and the question to OpenAI. For notes, it also sends the lesson’s narration when captions are available. |
| `CUNYANIMATE_TECTONIC` | Optional override for the Tectonic executable path. |
| `TECTONIC_CACHE_DIR` | Optional package cache override. Defaults to `~/Library/Caches/TectonicProject.Tectonic` on macOS. |

See the [local API guide](services/api/README.md) for storage and service configuration and the [Wave 07 tickets](docs/implementation/wave-07-student-experience/README.md) for implementation details.

## Try the workspace with sample data

Normal launches offer **Sign in to Brightspace**. To use a sample account, install the desktop dependencies with `npm ci`, build the app, and explicitly launch fixture mode from the repository root.

```sh
npm run build
npm start --workspace @cunyanimate/desktop -- --workspace-fixture=ready
```

Choose **Connect sample account**, then **Synthetic Automata**. Choose `lecture.pdf` or leave **Entire course** selected. Enter a question such as “How does a stack work?” and select **Submit question**. The workspace shows a sample passage on physical PDF page 3. Choose **Approve sample sources** to verify the approval flow.

## Build and test

```sh
npm run typecheck
npm run build
npm run smoke
npm run test:sync --workspace @cunyanimate/desktop
npm test --workspace @cunyanimate/brightspace
services/api/.venv/bin/python -m pytest -q services
```

`build` writes the compiled Electron main process and preload to `apps/desktop/dist/main.cjs` and `apps/desktop/dist/preload.cjs`. The React bundle and its assets are under `apps/desktop/dist/renderer/`. `start` opens the current compiled build. `smoke` runs the fixture workspace and Brightspace browsing scenarios in hidden Electron windows with temporary profiles. It covers keyboard submission, saved-session restore, canceled sign-in, invalid IPC arguments, access denial, expiry and reconnect, and delayed responses after disconnect. These checks use synthetic data without contacting CUNY.

To try an error path interactively, run `npm start --workspace @cunyanimate/desktop -- --workspace-fixture=expired` and submit a question. Substitute `empty`, `course-error`, `document-error`, `slow-documents`, `denied`, `unavailable`, `submit-error`, or `preview-empty` to reproduce another scenario. For `denied` and `unavailable`, select `lecture.pdf` before submitting. With `preview-stale`, the first approval requires a fresh review. The [sync fixture command](docs/implementation/wave-03-grounding-and-rendering/CA-302.md) also checks source review against the real Flask service using synthetic Brightspace data.

If startup fails, check the launching terminal. Run `npm run build` first when using `start` or `smoke` on a fresh checkout. Electron uses the operating system's per-user app data directory for a normal launch.
