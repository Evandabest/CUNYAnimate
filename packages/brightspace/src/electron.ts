import { app, BrowserWindow, safeStorage, session } from 'electron';
import { randomUUID } from 'node:crypto';
import { readFile, rename, rm, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { BrightspaceClient, BrightspaceError, type BrowserSession, type SessionStore } from '@cunyanimate/brightspace';

const tenantBaseUrl = 'https://brightspace.cuny.edu/';
const origin = new URL(tenantBaseUrl).origin;

type TenantCookie = { name: string; value: string; path: string; expires: number | null };
type Snapshot = { origin: string; cookies: TenantCookie[] };

function storageError() {
  return new BrightspaceError('storage_error', 'Brightspace session storage is unavailable. Check the OS keychain and try again.');
}

function usableCookies(cookies: TenantCookie[], path: string) {
  return cookies.filter(cookie => (cookie.expires === null || cookie.expires > Date.now() / 1000)
    && (path === cookie.path || path.startsWith(cookie.path.endsWith('/') ? cookie.path : cookie.path + '/')));
}

function validCookie(cookie: Partial<TenantCookie> | null): cookie is TenantCookie {
  return !!cookie && typeof cookie.name === 'string' && /^[!#$%&'*+.^_`|~\w-]+$/.test(cookie.name)
    && typeof cookie.value === 'string' && /^[\x21\x23-\x2b\x2d-\x3a\x3c-\x5b\x5d-\x7e]*$/.test(cookie.value)
    && typeof cookie.path === 'string' && cookie.path.startsWith('/')
    && (cookie.expires === null || Number.isFinite(cookie.expires));
}

function encryptedStore(path: string): SessionStore<Snapshot> {
  async function ensureEncryption() {
    if ((process.platform === 'linux' && safeStorage.getSelectedStorageBackend() === 'basic_text')
        || !await safeStorage.isAsyncEncryptionAvailable()) throw storageError();
  }

  return {
    async load() {
      try {
        const encrypted = await readFile(path);
        await ensureEncryption();
        const { result } = await safeStorage.decryptStringAsync(encrypted);
        const value = JSON.parse(result) as Partial<Snapshot> | null;
        if (value?.origin !== origin || !Array.isArray(value.cookies) || !value.cookies.every(validCookie)) throw storageError();
        return { origin, cookies: value.cookies };
      } catch (error) {
        if ((error as NodeJS.ErrnoException)?.code === 'ENOENT') return null;
        throw storageError();
      }
    },
    async save(snapshot) {
      const temporary = `${path}.${randomUUID()}.tmp`;
      try {
        await ensureEncryption();
        const encrypted = await safeStorage.encryptStringAsync(JSON.stringify(snapshot));
        await writeFile(temporary, encrypted, { flag: 'wx', mode: 0o600 });
        await rename(temporary, path);
      } catch {
        await rm(temporary, { force: true }).catch(() => {});
        throw storageError();
      }
    },
    async clear() {
      await rm(path, { force: true });
    },
  };
}

function browserSession(): BrowserSession<Snapshot> {
  return {
    async signIn(signal) {
      signal.throwIfAborted();
      const partition = session.fromPartition(`brightspace-login-${randomUUID()}`, { cache: false });
      partition.setPermissionCheckHandler(() => false);
      partition.setPermissionRequestHandler((_contents, _permission, done) => done(false));
      const window = new BrowserWindow({
        width: 960, height: 760, title: 'Sign in to Brightspace',
        webPreferences: { session: partition, sandbox: true, contextIsolation: true, nodeIntegration: false },
      });
      const contents = window.webContents;
      contents.setWindowOpenHandler(() => ({ action: 'deny' }));
      const allowHttps = (event: { preventDefault(): void; url: string }) => {
        if (!event.url.startsWith('https://')) event.preventDefault();
      };
      contents.on('will-navigate', allowHttps);
      contents.on('will-redirect', allowHttps);
      const close = () => { if (!window.isDestroyed()) window.destroy(); };
      signal.addEventListener('abort', close, { once: true });
      try {
        return await new Promise<Snapshot>((resolve, reject) => {
          window.once('closed', () => reject(new BrightspaceError('canceled', 'Brightspace sign-in was canceled.')));
          contents.on('did-finish-load', () => {
            void (async () => {
              const url = new URL(contents.getURL());
              if (url.origin !== origin || !/^\/d2l\/home(?:\/|$)/.test(url.pathname)) return;
              const cookies = (await partition.cookies.get({ domain: url.hostname }))
                .filter(cookie => cookie.domain?.replace(/^\./, '') === url.hostname)
                .map(cookie => ({
                  name: cookie.name, value: cookie.value, path: cookie.path ?? '/', expires: cookie.expirationDate ?? null,
                }))
                .filter(validCookie);
              if (cookies.some(cookie => cookie.name === 'd2lSessionVal' && cookie.value)) resolve({ origin, cookies });
            })().catch(() => reject(new BrightspaceError('connection_failed', 'Could not read the Brightspace sign-in result.')));
          });
          void window.loadURL(new URL('d2l/home', tenantBaseUrl).href).catch((error: NodeJS.ErrnoException) => {
            if (error.code !== 'ERR_ABORTED') reject(new BrightspaceError('network_error', 'Could not open Brightspace sign-in.'));
          });
        });
      } finally {
        signal.removeEventListener('abort', close);
        close();
        await partition.clearStorageData().catch(() => {});
      }
    },
    async open(snapshot) {
      if (snapshot.origin !== origin) throw storageError();
      return async (input, init) => {
        const url = new URL(String(input));
        if (url.origin !== origin || !url.pathname.startsWith('/d2l/api/')
            || init?.method !== 'GET' || url.username || url.password) {
          throw new BrightspaceError('invalid_request', 'Brightspace requests must target the configured tenant.');
        }
        const headers = new Headers(init.headers);
        const cookies = usableCookies(snapshot.cookies, url.pathname)
          .sort((left, right) => right.path.length - left.path.length);
        headers.set('Cookie', cookies.map(cookie => `${cookie.name}=${cookie.value}`).join('; '));
        return fetch(url, { ...init, headers, redirect: 'manual' });
      };
    },
  };
}

export function createDesktopBrightspaceClient(options: { lpVersion?: string; leVersion?: string } = {}) {
  return new BrightspaceClient({
    ...options, origin, browser: browserSession(), store: encryptedStore(join(app.getPath('userData'), 'brightspace-session.enc')),
  });
}
