import { BrightspaceError, type BrightspaceClient } from '@cunyanimate/brightspace';
import { workspaceFailure, type ConnectionState, type CourseWorkspaceAdapter, type WorkspaceError, type WorkspaceResult } from '../shared/desktop';
import { LocalIngestionError, type createLocalIngestionClient } from './document-sync.mts';
import { createSourceSession } from './source-session.mts';

type BrowsingClient = Pick<BrightspaceClient<unknown>,
  'origin' | 'restore' | 'getConnectionState' | 'getSessionSignal' | 'connect' | 'disconnect' | 'listCourses' | 'listDocuments' | 'downloadDocument'>;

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
    case 'local_service_unreachable': return { code, message: 'The local service is unavailable. Try again when it is running.' };
    case 'source_cache_busy': return { code, message: 'Cached materials are already being cleared.' };
    default: return { code: 'connector_error', message: 'Brightspace could not complete the request. Try again.' };
  }
}

function toViewError(error: unknown) {
  return connectorError(error instanceof BrightspaceError || error instanceof LocalIngestionError ? error.code : 'connector_error');
}

export function createBrightspaceWorkspace(client: BrowsingClient, service?: ReturnType<typeof createLocalIngestionClient>) {
  let readStartup = false;
  let startup: Promise<ConnectionState> | undefined;
  const sources = createSourceSession(client, service);

  function status(): ConnectionState {
    const { contract_version, state, account_id, updated_at, error } = client.getConnectionState();
    return { contract_version, state, account_id, updated_at, ...(error && { error: connectorError(error.code) }) };
  }

  async function connection(action: () => Promise<unknown>): Promise<ConnectionState> {
    try {
      await action();
      sources.observeConnection();
      return status();
    } catch (error) {
      return { ...status(), error: toViewError(error) };
    }
  }

  async function read<T>(action: () => Promise<T>): Promise<WorkspaceResult<T>> {
    const initial = sources.generation();
    try {
      const value = await action();
      if (initial === sources.generation()) return { ok: true, value };
    } catch (error) {
      const failure = toViewError(error);
      if (initial === sources.generation() || (failure.code === 'session_expired' && status().state === 'session_expired')) {
        return { ok: false, error: failure };
      }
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

  const workspace: CourseWorkspaceAdapter = {
    async getConnectionState() {
      if (!readStartup) {
        readStartup = true;
        startup = connection(() => client.restore()).finally(() => { startup = undefined; });
      }
      return startup ?? status();
    },
    connect() {
      readStartup = true;
      void sources.retire('account_switch').catch(() => {});
      return connection(() => client.connect());
    },
    disconnect() {
      readStartup = true;
      const revoke = sources.retire('sign_out');
      return connection(async () => {
        const [logout, local] = await Promise.allSettled([client.disconnect(), revoke]);
        if (logout.status === 'rejected') throw logout.reason;
        if (local.status === 'rejected') throw local.reason;
      });
    },
    listCourses() {
      return read(async () => (await client.listCourses()).map(({ courseId, title, code, sourceUrl, canAccess, status }) =>
        ({ courseId, title, code, sourceUrl: browsingLink(sourceUrl), canAccess, status })));
    },
    listDocuments(courseId) {
      const generation = sources.generation();
      return read(async () => {
        try {
          return (await client.listDocuments(courseId)).map(({ courseId, documentId, title, modulePath, sourceUrl, revisionHint, sizeBytes }) =>
            ({ courseId, documentId, title, modulePath, sourceUrl: browsingLink(sourceUrl), revisionHint, sizeBytes, supported: true }));
        } catch (error) {
          if (generation === sources.generation() && error instanceof BrightspaceError
              && ['access_denied', 'resource_unavailable'].includes(error.code)) {
            await sources.markCourseUnavailable(courseId).catch(() => {});
          }
          throw error;
        }
      });
    },
    async clearCachedMaterials() {
      try {
        await sources.clearCache();
        return { ok: true, value: null };
      } catch (error) {
        return { ok: false, error: toViewError(error) };
      }
    },
    async submitQuestion() {
      return workspaceFailure('preview_unavailable', 'Source preview is not available yet.');
    },
  };
  return { ...workspace, sources };
}
