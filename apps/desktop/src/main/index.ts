import { app, BrowserWindow, clipboard, net, protocol, session, shell } from 'electron';
import { createDesktopBrightspaceClient } from '@cunyanimate/brightspace/electron';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { FIXTURE_RENDERER_ARGUMENT } from '../shared/desktop';
import { runBrightspaceSmoke } from './brightspace-smoke';
import { createBrightspaceWorkspace } from './brightspace-workspace';
import { checkBrightspaceBrowsing, createBrowsingFixture } from './browsing-smoke';
import { createLocalIngestionClient } from './document-sync.mts';
import { createLessonJobs } from './lesson-jobs.mts';
import { createFixtureMaterialLibrary, createMaterialLibrary } from './material-library.mts';
import { checkFixtureScreen, recordQuestionSubmissions } from './smoke';
import { createSourceReview } from './source-review.mts';
import { createFixtureWorkspace, workspaceScenario } from './workspace-fixture';
import { registerWorkspaceHandlers } from './workspace-ipc';
import { createFixtureLessonLibrary, createLessonLibrary } from './lesson-library.mts';
import { createPdfLibrary } from './pdf-library.mts';

const appOrigin = 'cunyanimate://desktop';
const appUrl = `${appOrigin}/index.html`;
const smoke = process.argv.includes('--smoke');
const brightspaceSmoke = process.argv.includes('--brightspace-smoke');
const browsingSmoke = process.argv.find((argument) => argument.startsWith('--browsing-smoke='))?.split('=')[1];
const useFixture = smoke || process.argv.some((argument) => argument.startsWith('--workspace-fixture='));
let mainWindow: BrowserWindow | null = null;
const rendererFiles = new Map(
  ['index.html', 'index.js', 'index.css', 'libre-franklin.ttf'].map((file) => [
    `${appOrigin}/${file}`,
    pathToFileURL(join(__dirname, 'renderer', file)).href,
  ]),
);

const scenario = workspaceScenario();
const fixture = useFixture ? createFixtureWorkspace(scenario) : undefined;
const recorded = smoke && fixture ? recordQuestionSubmissions(fixture) : undefined;
const jobSmoke = browsingSmoke === 'jobs' && !!process.env.CUNYANIMATE_SMOKE_PROFILE;
const restoreBrowsing = browsingSmoke === 'restore' || jobSmoke;
const browsingFixture = browsingSmoke ? createBrowsingFixture(restoreBrowsing,
  jobSmoke ? Buffer.from(process.env.CUNYANIMATE_SMOKE_PDF ?? '', 'base64') : undefined) : undefined;

/** Chromium's built-in PDF viewer (a component extension) used for lecture PDFs (CA-711). */
const PDF_VIEWER = 'chrome-extension://mhjfbmdgcfjbbpaeojofohoefgiehjai';

protocol.registerSchemesAsPrivileged([
  // stream: lets <video> seek with Range requests against the lessons/ route.
  { scheme: 'cunyanimate', privileges: { standard: true, secure: true, stream: true } },
]);

if ((smoke || brightspaceSmoke || browsingSmoke) && process.env.CUNYANIMATE_SMOKE_PROFILE) {
  app.setPath('userData', process.env.CUNYANIMATE_SMOKE_PROFILE);
}

function fail(error: unknown): void {
  console.error('[CUNYAnimate] Desktop startup failed.', error);
  app.exit(1);
}

async function openDesktop(): Promise<void> {
  const window = new BrowserWindow({
    width: 1050,
    height: 720,
    minWidth: 420,
    minHeight: 420,
    show: false,
    webPreferences: {
      preload: join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      // CA-711: Chromium's PDF viewer shows lecture PDFs from blob URLs in a frame.
      plugins: true,
      additionalArguments: useFixture ? [FIXTURE_RENDERER_ARGUMENT] : [],
    },
  });
  mainWindow = window;
  window.on('closed', () => { mainWindow = null; });

  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  window.webContents.on('will-frame-navigate', (event) => {
    // Only a frame inside the app window may load: an in-app lecture PDF (a blob from main), and
    // the PDF viewer's own content frame inside it.
    const inViewer = event.url.startsWith(`${PDF_VIEWER}/`) && !!event.frame?.parent?.url.startsWith(`${PDF_VIEWER}/`);
    if (event.isMainFrame || !(event.url.startsWith('blob:cunyanimate://desktop/') || inViewer)) event.preventDefault();
  });
  window.webContents.on('preload-error', (_event, _path, error) => fail(error));
  window.webContents.on('render-process-gone', (_event, details) => fail(details));

  await window.loadURL(appUrl);
  if (recorded) {
    await checkFixtureScreen(window.webContents, scenario, recorded.requests);
    console.log(`Desktop workspace smoke passed: ${scenario}`);
    window.close();
  } else if (browsingFixture) {
    await checkBrightspaceBrowsing(window.webContents, browsingFixture, restoreBrowsing, jobSmoke);
    console.log(`Brightspace browsing smoke passed: ${browsingSmoke}`);
    window.close();
  } else {
    window.show();
  }
}

void app.whenReady().then(async () => {
  if (brightspaceSmoke) {
    if (!process.env.CUNYANIMATE_SMOKE_PROFILE) {
      console.error('Use the smoke:brightspace script to launch with a temporary profile.');
      app.exit(1);
      return;
    }
    await runBrightspaceSmoke();
    return;
  }
  let lessons = createFixtureLessonLibrary();
  let pdfs: ReturnType<typeof createPdfLibrary> | undefined;
  protocol.handle('cunyanimate', (request) => {
    const media = /^cunyanimate:\/\/desktop\/lessons\/([A-Za-z0-9_-]{1,128})\/(video|captions)$/.exec(request.url);
    if (media && request.method === 'GET') {
      return lessons.media(media[1], media[2] as 'video' | 'captions', request.headers.get('Range'));
    }
    const file = rendererFiles.get(request.url);
    return request.method === 'GET' && file
      ? net.fetch(file)
      : new Response(null, { status: 404 });
  });
  // CA-711: Chromium's built-in PDF viewer (a component extension) must pass its own checks
  // to load a document; every other origin keeps no permissions.
  session.defaultSession.setPermissionCheckHandler((_contents, _permission, origin) => origin.startsWith(PDF_VIEWER));
  session.defaultSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));

  const client = fixture ? undefined : browsingFixture?.client ?? createDesktopBrightspaceClient({
    lpVersion: process.env.CUNYANIMATE_BRIGHTSPACE_LP_VERSION,
    leVersion: process.env.CUNYANIMATE_BRIGHTSPACE_LE_VERSION,
  });
  const token = process.env.CUNYANIMATE_LOCAL_TOKEN;
  const service = client && (!browsingFixture || jobSmoke) && token ? createLocalIngestionClient(
    process.env.CUNYANIMATE_LOCAL_ORIGIN ?? `http://127.0.0.1:${process.env.CUNYANIMATE_PORT ?? '8750'}`, token,
  ) : undefined;
  const liveWorkspace = client ? createBrightspaceWorkspace(client, service) : undefined;
  pdfs = client && (!browsingFixture || jobSmoke) ? createPdfLibrary(client, join(app.getPath('userData'), 'pdf-cache')) : undefined;
  if (liveWorkspace && pdfs) {
    // Cached lecture PDFs go with the session and with the cached materials.
    const { disconnect, clearCachedMaterials } = liveWorkspace;
    liveWorkspace.disconnect = async () => { await pdfs?.clear().catch(() => {}); return disconnect(); };
    liveWorkspace.clearCachedMaterials = async () => { await pdfs?.clear().catch(() => {}); return clearCachedMaterials(); };
  }
  const workspace = recorded?.adapter ?? fixture ?? liveWorkspace!;
  const review = createSourceReview(workspace, {
    origin: client?.origin, localApi: service, sources: liveWorkspace?.sources,
    fixture: useFixture ? scenario : undefined,
    openSource: useFixture ? async () => {} : (url) => shell.openExternal(url),
  });
  if (liveWorkspace && service) {
    let shutdown: 'running' | 'revoking' | 'revoked' = 'running';
    app.on('before-quit', event => {
      if (shutdown === 'revoked') return;
      event.preventDefault();
      if (shutdown === 'revoking') return;
      shutdown = 'revoking';
      void liveWorkspace.sources.retire('shutdown').catch(() => {
        console.error('Could not revoke the local account scope during shutdown.');
      }).finally(() => {
        shutdown = 'revoked';
        app.quit();
      });
    });
  }
  const library = useFixture ? createFixtureMaterialLibrary() : createMaterialLibrary(service ? liveWorkspace?.sources : undefined);
  lessons = useFixture ? createFixtureLessonLibrary() : createLessonLibrary(service ? liveWorkspace?.sources : undefined, service, {
    origin: client?.origin, openExternal: (url) => shell.openExternal(url),
    readPdf: pdfs ? (courseId, documentId) => pdfs!.bytes(courseId, documentId) : undefined,
  });
  lessons.copyText = async (text) => { clipboard.writeText(text); return { ok: true as const, value: null }; };
  registerWorkspaceHandlers(workspace, review, createLessonJobs(liveWorkspace?.sources, service), library, lessons, (event) => {
    const sender = event.senderFrame;
    return event.sender === mainWindow?.webContents && sender !== null && sender === event.sender.mainFrame && sender.url === appUrl;
  });

  if (!smoke && !brightspaceSmoke && !browsingSmoke) {
    app.on('activate', () => {
      if (!mainWindow) void openDesktop().catch(fail);
    });
  }
  await openDesktop();
}).catch(fail);

app.on('window-all-closed', () => {
  if (!brightspaceSmoke && (smoke || browsingSmoke || process.platform !== 'darwin')) app.quit();
});
