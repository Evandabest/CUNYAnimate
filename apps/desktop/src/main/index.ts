import { app, BrowserWindow, ipcMain, net, protocol, session } from 'electron';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { workspaceChannels } from '../shared/desktop';
import { runBrightspaceSmoke } from './brightspace-smoke';
import { checkFixtureScreen, recordQuestionSubmissions } from './smoke';
import { createFixtureWorkspace, workspaceScenario } from './workspace-fixture';

const appOrigin = 'cunyanimate://desktop';
const appUrl = `${appOrigin}/index.html`;
const smoke = process.argv.includes('--smoke');
const brightspaceSmoke = process.argv.includes('--brightspace-smoke');
let mainWindow: BrowserWindow | null = null;
const rendererFiles = new Map(
  ['index.html', 'index.js', 'index.css'].map((file) => [
    `${appOrigin}/${file}`,
    pathToFileURL(join(__dirname, 'renderer', file)).href,
  ]),
);

const scenario = workspaceScenario();
const fixture = createFixtureWorkspace(scenario);
const recorded = smoke ? recordQuestionSubmissions(fixture) : undefined;
const workspace = recorded?.adapter ?? fixture;

protocol.registerSchemesAsPrivileged([
  { scheme: 'cunyanimate', privileges: { standard: true, secure: true } },
]);

if ((smoke || brightspaceSmoke) && process.env.CUNYANIMATE_SMOKE_PROFILE) {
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
    },
  });
  mainWindow = window;
  window.on('closed', () => { mainWindow = null; });

  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  window.webContents.on('will-frame-navigate', (event) => event.preventDefault());
  window.webContents.on('preload-error', (_event, _path, error) => fail(error));
  window.webContents.on('render-process-gone', (_event, details) => fail(details));

  await window.loadURL(appUrl);
  if (recorded) {
    await checkFixtureScreen(window.webContents, scenario, recorded.requests);
    console.log(`Desktop workspace smoke passed: ${scenario}`);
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
  protocol.handle('cunyanimate', (request) => {
    const file = rendererFiles.get(request.url);
    return request.method === 'GET' && file
      ? net.fetch(file)
      : new Response(null, { status: 404 });
  });
  session.defaultSession.setPermissionCheckHandler(() => false);
  session.defaultSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));

  function handle<Args extends unknown[]>(channel: string, action: (...args: Args) => unknown) {
    ipcMain.handle(channel, (event, ...args: Args) => {
      const sender = event.senderFrame;
      if (event.sender !== mainWindow?.webContents || !sender || sender !== event.sender.mainFrame || sender.url !== appUrl) {
        throw new Error('Unrecognized desktop renderer.');
      }
      return action(...args);
    });
  }

  handle(workspaceChannels.getConnectionState, workspace.getConnectionState);
  handle(workspaceChannels.connect, workspace.connect);
  handle(workspaceChannels.disconnect, workspace.disconnect);
  handle(workspaceChannels.listCourses, workspace.listCourses);
  handle(workspaceChannels.listDocuments, workspace.listDocuments);
  handle(workspaceChannels.submitQuestion, workspace.submitQuestion);

  app.on('activate', () => {
    if (!mainWindow) void openDesktop().catch(fail);
  });
  await openDesktop();
}).catch(fail);

app.on('window-all-closed', () => {
  if (!brightspaceSmoke && (smoke || process.platform !== 'darwin')) app.quit();
});
