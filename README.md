# CUNYAnimate

CUNYAnimate is a desktop study app in development for CUNY students. The desktop scaffold starts with a synthetic course and a fixture-backed status screen. See the [project vision](PROJECT_VISION.md) and [implementation plan](IMPLEMENTATION_PLAN.md) for the Brightspace-to-video workflow.

## Run the desktop scaffold

The initial development and smoke-test target is Windows 11 x64 with Node.js **24.17.0** and npm **11.11.1**. The pilot OS selection remains open. Electron is pinned in the workspace lockfile and supplies its own runtime when the app launches.

From the repository root in a desktop session, install and launch the fixture shell.

```sh
npm ci
npm run dev
```

`dev` builds from source with inline source maps and opens the Electron window. The first launch may download the pinned Electron binary. Rerun `dev` after editing the source. The window shows **Desktop app ready** and **Introduction to Computer Science**. The fixture requires no accounts, local service, or provider credentials.

## Build and test

```sh
npm run typecheck
npm run build
npm run smoke
npm start
```

`build` writes the compiled Electron main process and preload to `apps/desktop/dist/main.cjs` and `apps/desktop/dist/preload.cjs`. The React bundle and its assets are under `apps/desktop/dist/renderer/`. `start` opens the current compiled build. `smoke` launches that build in a hidden window with a temporary profile. It checks the rendered course, the allowlisted preload method, and the absence of Node globals and raw Electron access. It exits automatically.

If startup fails, check the launching terminal. Run `npm run build` first when using `start` or `smoke` on a fresh checkout. Electron uses the operating system's per-user app data directory for a normal launch.
