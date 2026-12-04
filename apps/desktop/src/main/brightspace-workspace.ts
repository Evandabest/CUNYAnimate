import { BrightspaceError, type BrightspaceClient } from '@cunyanimate/brightspace';
import { workspaceFailure, type ConnectionState, type CourseWorkspaceAdapter, type WorkspaceError, type WorkspaceResult } from '../shared/desktop';

type BrowsingClient = Pick<BrightspaceClient<unknown>,
  'origin' | 'restore' | 'getConnectionState' | 'connect' | 'disconnect' | 'listCourses' | 'listDocuments'>;

function connectorError(code: string): WorkspaceError {
  switch (code) {
    case 'canceled': return { code, message: 'Brightspace sign-in was canceled. You can try again.' };
    case 'session_expired': return { code, message: 'Your Brightspace session expired. Sign in again to continue.' };
    case 'access_denied': return { code, message: 'Brightspace denied access. Check your permissions and try again.' };
    case 'resource_unavailable': return { code, message: 'This Brightspace resource is no longer available.' };
    case 'network_error': return { code, message: 'Brightspace could not be reached. Check your connection and try again.' };
    case 'rate_limited': return { code, message: 'Brightspace is busy. Try again in a moment.' };
    case 'storage_error': return { code, message: 'Could not use the saved Brightspace session. Check your system credential store and try again.' };
    case 'connection_busy': return { code, message: 'A Brightspace connection change is already in progress.' };
    case 'invalid_id': return { code, message: 'Select a valid Brightspace item.' };
    default: return { code: 'connector_error', message: 'Brightspace could not complete the request. Try again.' };
  }
}

function toViewError(error: unknown) {
  return connectorError(error instanceof BrightspaceError ? error.code : 'connector_error');
}

export function createBrightspaceWorkspace(client: BrowsingClient): CourseWorkspaceAdapter {
  let readStartup = false;
  let startup: Promise<ConnectionState> | undefined;
  let generation = 0;

  function status(): ConnectionState {
    const { contract_version, state, account_id, updated_at, error } = client.getConnectionState();
    return { contract_version, state, account_id, updated_at, ...(error && { error: connectorError(error.code) }) };
  }

  async function connection(action: () => Promise<unknown>): Promise<ConnectionState> {
    try {
      await action();
      return status();
    } catch (error) {
      return { ...status(), error: toViewError(error) };
    }
  }

  async function read<T>(action: () => Promise<T>): Promise<WorkspaceResult<T>> {
    const initial = generation;
    try {
      const value = await action();
      if (initial === generation) return { ok: true, value };
    } catch (error) {
      if (initial === generation) return { ok: false, error: toViewError(error) };
    }
    return workspaceFailure('canceled', 'The Brightspace connection changed.');
  }

  function browsingLink(value: string | null) {
    if (!value) return null;
    const url = new URL(value);
    return url.origin === client.origin && url.protocol === 'https:' && !url.username && !url.password
      ? `${url.origin}${url.pathname}`
      : null;
  }

  return {
    async getConnectionState() {
      if (!readStartup) {
        readStartup = true;
        startup = connection(() => client.restore()).finally(() => { startup = undefined; });
      }
      return startup ?? status();
    },
    connect() {
      readStartup = true;
      ++generation;
      return connection(() => client.connect());
    },
    disconnect() {
      readStartup = true;
      ++generation;
      return connection(() => client.disconnect());
    },
    listCourses() {
      return read(async () => (await client.listCourses()).map(({ courseId, title, code, sourceUrl, canAccess }) =>
        ({ courseId, title, code, sourceUrl: browsingLink(sourceUrl), canAccess })));
    },
    listDocuments(courseId) {
      return read(async () => (await client.listDocuments(courseId)).map(({ courseId, documentId, title, modulePath, sourceUrl, revisionHint, sizeBytes }) =>
        ({ courseId, documentId, title, modulePath, sourceUrl: browsingLink(sourceUrl), revisionHint, sizeBytes, supported: true })));
    },
    async submitQuestion() {
      return workspaceFailure('preview_unavailable', 'Source preview is not available yet.');
    },
  };
}
