# Wave 07 handoff

Written 2026-12-04 at the end of a coding session, for the next one. Branch: `wave-07/student-experience` (based on `main` at 42bb7f1). Tickets and acceptance criteria: [README.md](README.md).

## Where things stand

| Ticket | State |
| --- | --- |
| CA-701 – CA-712 | Done, committed, each verified against the live app with a real Brightspace account. |
| CA-716 — LaTeX notes with TikZ diagrams | Done and committed (added mid-wave at the student's request). Unit and sandbox tests pass; **not yet checked end to end in the live app** (see "Next steps"). |
| CA-713 — Per-course tabs | Done (WIP `b82ddbd` + the CA-713/714 commit). |
| CA-714 — Interface revamp | Done: new stylesheet, smoke scripts updated, screenshots checked at 1440×900 and 1024×768 in the live app. Remaining polish: a 720px-wide screenshot, a contrast audit of the header select, and a live end-to-end click-through of the Notes PDF (CA-716). |
| CA-715 — README | Not started. |

Test status at the WIP commit:

- Python: `services/api/.venv/bin/python -m pytest -q services` gives 460 passed.
- `bash scripts/check-ca503.sh` passes.
- Desktop: `npx tsc --noEmit` is clean, and `npm run test:sync` gives 32 passed.
- `npm run smoke`: all 13 runs pass (11 workspace scenarios + 2 browsing), after the CA-713/714 commit.

## CA-713 / CA-714 (now finished; kept for reference)

### What the WIP commit changed

All in `apps/desktop/src`.

**`renderer/index.tsx` was restructured:**

- **Header (CUNY blue):** the wordmark, a course dropdown `#course-switcher`, a connection status line and an **Account** menu with Sign in again and Disconnect. The switcher is portalled into `.header-slot`, and it has optgroups for Current and Archived.
- **Home (`section.courses`):**
  - The heading is "Your courses".
  - A `#course-filter` select (Current / Archived / All) and a **Manage** menu with Refresh courses and Clear cached materials.
  - The course list is `ul.course-list > li > button.course-row[data-course-id]`. It replaces the radio buttons the student disliked.
- **Course page (`CourseView`):**
  - A breadcrumb, a masthead (code · term · section · campus, with the course name as the h1), and Ask / Lessons (n) / Materials (n) tabs.
  - All three panels stay mounted, using `hidden`, so a download, job or draft survives a tab switch.
  - The course's materials list loads once in `CourseView` and is shared by Ask and Materials.
- **Ask tab (`QuestionForm`):** the lecture select and question box. It no longer loads documents or shows the MaterialPicker; the MaterialPicker moved to the Materials tab.

**Other files:**

- `renderer/menu.tsx`: `Menu` (a disclosure menu whose items stay in the DOM, hidden, while it is closed), plus `Tabs` and `TabPanel` (arrow, Home and End keys).
- `shared/course-name.ts`: `parseCourseName`, `shortCourseName` and `courseDetails`, which turn "2026 FA [1] CSC 30400 D [19247] Name [Lecture] [City College]" into its parts. Tested in `test/course-name.test.mjs`.
- `renderer/lesson-player.tsx`: `LessonLibrary` takes a `courseId` filter, an `onItems` callback (for counts) and `onAsk` (for the empty state).

### Still to do

1. **Write the new `renderer/styles.css`.** The agreed design plan:
   - **Palette:** CUNY Blue `#0033A1` (bar, primary buttons, active tab), CUNY Gold `#FFB71B` (a 3px rule under the bar and focus rings only; it is not a text color), ink `#15233F`, canvas `#F4F6FA`, lines `#D6DDE8`, and chalkboard `#26382F` (only for lesson media and the video frame).
   - **Type:** a serif (`Charter, 'Iowan Old Style', Georgia, serif`) for h1 and the course name; the system sans for everything else; scale 13 / 15 / 17 / 21 / 28 / 38. The CSP allows no web fonts, so use only system fonts.
   - **Course list:** styled like the CUNY Schedule of Classes. The code column uses tabular numerals; title, then details (term · section · campus), then the lesson count at the right. Rows are separated by hairlines, not cards.
   - **Components:**
     - One card style: white, a 1px line, radius 10px; small controls get radius 6px.
     - Buttons: primary blue, secondary outline. A hover darkens one step and a press moves down 1px.
     - Tap targets are at least 44px.
   - **Motion and rules:** one 120ms fade for tab panels, off under `prefers-reduced-motion`. No violet. Text is left-aligned.
   - **Classes to style:**
     - Header and menus: `.app-header`, `.header-slot`, `.course-switcher`, `.connection-status.is-connected`, `.menu`, `.menu-button`, `.chevron`, `.menu-list`.
     - Home: `.page-head`, `.toolbar`, `.course-list`, `.course-row`, `.course-code`, `.course-title`, `.course-details`, `.course-count`.
     - Course page: `.course-view`, `.breadcrumb`, `.masthead`, `.masthead-meta`, `.tab-panel`.
     - Shared: `.panel`, `.panel-head`, `.notice(.is-error)`, `.inline-alert`, `.empty`, `.lede`, `.ask-form`, `.form-actions`.
   - Keep every existing class used by the other components; list them with `grep -oh 'className="[^"]*"' src/renderer/*.tsx | sort -u`.
   - The quiz's unanswered choices currently look greyed out after an answer; make them plain.
2. **Update `src/main/smoke.ts`:**
   - The `course(id)` helper should click `button.course-row[data-course-id="…"]` when the home list is shown, and otherwise set `#course-switcher`.
   - Keyboard flow after connecting:
     1. Focus starts on the h1 "Your courses".
     2. Tab goes to `#course-filter`, then Tab and Space open the first course row.
     3. Focus moves to the course h1, then Tab goes to the Ask tab, then Tab goes to `#lecture`, then `#question`, then submit.
   - The "Download all (1)" and "Choose lectures" steps now belong to the Materials tab.
   - `.courses [role=status]` and `[role=alert]` checks still apply on the home page.
3. **Update `src/main/browsing-smoke.ts`:** replace `input[value="910001"]` with `button.course-row[data-course-id="910001"]`. "Refresh materials" is now on the Materials tab; it stays in the DOM, so `.click()` still works.
4. Take screenshots at 1440×900 and 1024×768 (the CDP helpers are described below), check focus rings and contrast, then remove "WIP" by committing the finished CA-713 and CA-714 commits.

## Next steps after that

1. **Check CA-716 live:**
   1. Restart the service; it applies migration 0008.
   2. Open a lesson, go to Notes and choose **Rewrite notes**.
   3. Expect a typeset PDF with a TikZ diagram.
   4. Check Copy LaTeX and the Typeset / Text switch.
   5. If compiles fail, look for `[study]` lines in the service log. The model gets one repair round with the TeX errors.
2. **CA-715:** update the root README with:
   - The features of CA-701 – CA-716.
   - How to run with the live worker, with env vars `CUNYANIMATE_WORKER=live`, `CUNYANIMATE_SPEECH=edge|local`, `CUNYANIMATE_RENDERER=frames|toolkit`, `CUNYANIMATE_LESSONS_DIR`, `OPENAI_API_KEY`, `OPENAI_MODEL`, `CUNYANIMATE_TECTONIC` and `TECTONIC_CACHE_DIR`.
   - The `lessons/` folder, which is gitignored.
   - Session keep-alive and Sign in again.
   - LaTeX setup: `brew install tectonic`, then `python -m services.generation.latex` once.
3. Run every suite, push the branch to GitHub and open a PR into `main`. The PR should mention:
   - The known cosmetic issue: the transition table renders as a labeled diagram in 3 columns.
   - That migrations 0005–0008 apply to existing databases.

## How the live app was run

Throughout this session the work happened in a scratch clone. `origin` is the local repository at `/Users/evandabest/projects/CUNYAnimate`, and this branch has been pushed there. Work from that repository; run commands from the repo root.

- Node 24 is required for the desktop app (ESM `.mts` with type stripping).
- The live service:
  ```sh
  cd services/api
  set -a; . ../../.env; set +a     # OpenAI settings; never print them
  PATH=/opt/homebrew/bin:$PATH CUNYANIMATE_WORKER=live CUNYANIMATE_SPEECH=edge CUNYANIMATE_RENDERER=frames \
    CUNYANIMATE_LESSONS_DIR=$PWD/../../lessons CUNYANIMATE_LOCAL_TOKEN=<token> .venv/bin/python -m cunyanimate_api
  ```
  The startup line reports `worker: live; notes and quizzes: on`.
- The desktop app:
  ```sh
  cd apps/desktop
  npm run build
  CUNYANIMATE_LOCAL_TOKEN=<same token> electron . --remote-debugging-port=9777
  ```
  Do not export `OPENAI_API_KEY` into Electron.
- To inspect the running app, connect to `http://127.0.0.1:9777/json`. Evaluate JavaScript in the `cunyanimate://desktop/index.html` page target, and use `Page.captureScreenshot` for screenshots. The lecture PDF viewer appears as a `chrome-extension://mhjf…` frame target.
- The student signs in through the Brightspace window. Never type or log credentials, MFA codes, cookies, keys, course excerpts or student identifiers.

## Decisions and gotchas worth knowing

- **PDF viewer (CA-711):**
  - Chromium's viewer would not load from the custom `cunyanimate://` route.
  - Main now hands PDF bytes over IPC, and the window shows them from a `blob:` URL.
  - It needs three things in `main/index.ts`:
    - `plugins: true`
    - a permission-check allowance for the PDF viewer's extension origin only (`PDF_VIEWER`)
    - a `will-frame-navigate` exception for the viewer's own inner frame
- **Copying:** clipboard writes go through main (`copyText` IPC), because `navigator.clipboard` fails when the window is not focused.
- **Study writing is synchronous:** `POST /v1/videos/{id}/study` takes 30–120 s, and the desktop timeout is 300 s. Only one request per lesson and kind can run at a time (409 `study_in_progress`).
- **LaTeX sandbox (CA-716):** the `sandbox-exec` profile in `services/generation/latex.py` is allow-by-default with these denies:
  - network
  - reads under `/Users`, `/Volumes` and `/private/tmp`, except the TeX cache and the job folder
  - writes outside the job folder

  A deny-by-default profile made Tectonic abort silently. Compiles use `--only-cached`, so any new package or font size must be added to `WARMUP_BODY` and warmed once.
- **Text fitting (CA-703):** board text is fitted in the frame page by `fitScene` in `ca304/frames.py`. The JS helpers are named `spanOf` and `topOf` because a function named `top` collides with `window.top`.
- **Archived courses:** `courseStatus` in `packages/brightspace/src/client.ts` uses IsActive and EndDate, then the CUNY term prefix with 21 days of grace.

## Update (later in the same session)

- The stylesheet was written to the design plan above; smoke.ts uses `.course-row[data-course-id]` or `#course-switcher`, the new Tab order, and arrow keys on the course tabs; browsing-smoke expects the status text "Not signed in".
- A lecture Brightspace denies is dropped from the Ask list again until the materials refresh (a regression from the refactor, caught by the `denied` smoke).
- The home list sorts courses with a code first, by code; trainings without a code come after.
- **Next:** CA-716 live check, CA-715 README, full suites, then push to GitHub and open the PR (see "Next steps after that").
