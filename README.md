# CUNYAnimate

CUNYAnimate is a desktop study app in development for CUNY students. The course workspace can browse Brightspace enrollments and eligible lecture PDFs. See the [project vision](PROJECT_VISION.md) and [implementation plan](IMPLEMENTATION_PLAN.md) for the Brightspace-to-video workflow.

## Run the course workspace

The initial development and smoke-test target is Windows 11 x64 with Node.js **24.17.0** and npm **11.11.1**. The pilot OS selection remains open. Electron is pinned in the workspace lockfile and supplies its own runtime when the app launches.

From the repository root in a desktop session, install and launch the app.

```sh
npm ci
npm run dev
```

`dev` builds from source with inline source maps and opens the Electron window. The first launch may download the pinned Electron binary. Rerun `dev` after editing the source.

With an authorized CUNY account, select **Sign in to Brightspace** and complete sign-in and MFA in the separate window. The app verifies any saved session on launch. After signing in, select a course to see its available lecture PDFs. Use **Refresh courses** or **Refresh materials** to reload the lists, or **Disconnect** to clear the app's saved session. Live browsing ends at material selection until the source preview and ingestion work lands. Review the [Brightspace setup and access requirements](packages/brightspace/README.md) before trying a real account.

To try the full fixture interaction without credentials, build the app and launch fixture mode.

```sh
npm run build
npm start --workspace @cunyanimate/desktop -- --workspace-fixture=ready
```

Choose **Connect sample account**, then **Synthetic Automata**. Choose `lecture.pdf` or leave **Entire course** selected. Enter a question such as “How does a stack work?” and select **Submit question**. The workspace confirms the course, lecture scope, and trimmed question. For either scope, the course must have an available PDF. Questions may contain up to 500 characters after trimming.

## Build and test

```sh
npm run typecheck
npm run build
npm run smoke
npm start
```

`build` writes the compiled Electron main process and preload to `apps/desktop/dist/main.cjs` and `apps/desktop/dist/preload.cjs`. The React bundle and its assets are under `apps/desktop/dist/renderer/`. `start` opens the current compiled build. `smoke` runs the fixture workspace and Brightspace browsing scenarios in hidden Electron windows with temporary profiles. It covers keyboard submission, saved-session restore, canceled sign-in, invalid IPC arguments, access denial, expiry and reconnect, and delayed responses after disconnect. These checks use synthetic data without contacting CUNY.

To try an error path interactively, run `npm start --workspace @cunyanimate/desktop -- --workspace-fixture=expired` and submit a question. Substitute `empty`, `course-error`, `document-error`, `slow-documents`, `denied`, `unavailable`, or `submit-error` to reproduce another scenario. For `denied` and `unavailable`, select `lecture.pdf` before submitting.

If startup fails, check the launching terminal. Run `npm run build` first when using `start` or `smoke` on a fresh checkout. Electron uses the operating system's per-user app data directory for a normal launch.
