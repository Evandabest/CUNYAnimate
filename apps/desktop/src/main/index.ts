import { app, BrowserWindow, ipcMain, net, protocol, session } from 'electron';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { GET_STATUS, type DesktopApi } from '../shared/desktop';
import { checkFixtureScreen } from './smoke';
import { runBrightspaceSmoke } from './brightspace-smoke';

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

const fixture: DesktopApi = {
  async getStatus() {
    return { status: 'ready', course: { id: 'cs-intro', title: 'Introduction to Computer Science' } };
  },
};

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
    width: 920,
    height: 640,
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
  if (smoke) {
    await checkFixtureScreen(window.webContents);
    console.log('Desktop smoke passed: fixture rendered and renderer isolation verified.');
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

  ipcMain.handle(GET_STATUS, (event) => {
    const sender = event.senderFrame;
    if (!sender || sender !== event.sender.mainFrame || sender.url !== appUrl) {
      throw new Error('Unrecognized desktop renderer.');
    }
    return fixture.getStatus();
  });

  app.on('activate', () => {
    if (!mainWindow) void openDesktop().catch(fail);
  });
  await openDesktop();
}).catch(fail);

app.on('window-all-closed', () => {
  if (!brightspaceSmoke && (smoke || process.platform !== 'darwin')) app.quit();
});
