import { randomUUID } from 'node:crypto';
import { BrightspaceError, type BrightspaceClient } from '@cunyanimate/brightspace';
import {
  LocalIngestionError, syncDocument, type ActiveAccount, type DocumentSyncResult, type ScopeInvalidation,
  type createLocalIngestionClient,
} from './document-sync.mts';

type SessionClient = Pick<BrightspaceClient<unknown>, 'getConnectionState' | 'getSessionSignal' | 'downloadDocument'>;
type SourceService = ReturnType<typeof createLocalIngestionClient>;
type Session = {
  generation: number;
  account: ActiveAccount;
  controller: AbortController;
  signal: AbortSignal;
  ready?: Promise<void>;
};

function canceled() {
  return new BrightspaceError('canceled', 'The Brightspace connection changed.');
}

export function createSourceSession(client: SessionClient, service?: SourceService) {
  let generation = 0;
  let active: Session | undefined;
  let clearing = false;
  let queue = Promise.resolve();
  const revocations = new Map<string, ScopeInvalidation>();

  function serialize<T>(action: () => Promise<T>): Promise<T> {
    const result = queue.then(action);
    queue = result.then(() => {}, () => {});
    return result;
  }

  async function flushRevocations() {
    for (const [accountId, reason] of revocations) {
      await service?.invalidateScope(accountId, reason);
      revocations.delete(accountId);
    }
  }

  function retire(reason?: ScopeInvalidation) {
    const prior = active;
    active = undefined;
    ++generation;
    prior?.controller.abort();
    if (prior && reason && service) revocations.set(prior.account.accountId, reason);
    return serialize(flushRevocations);
  }

  function current() {
    if (clearing) throw new LocalIngestionError('source_cache_busy');
    const state = client.getConnectionState();
    if (state.state !== 'connected' || !state.account_id) {
      throw new BrightspaceError('session_expired', 'Reconnect to Brightspace.');
    }
    const browserSignal = client.getSessionSignal(state.account_id);
    if (active?.account.accountId === state.account_id && !active.signal.aborted) return active;
    if (active) void retire('account_switch').catch(() => {});
    const controller = new AbortController();
    const session = {
      generation,
      account: { accountId: state.account_id, scopeToken: randomUUID() },
      controller,
      signal: AbortSignal.any([browserSignal, controller.signal]),
    };
    session.signal.addEventListener('abort', () => {
      queueMicrotask(() => {
        if (active !== session || session.controller.signal.aborted) return;
        const reason = client.getConnectionState().state === 'session_expired' ? 'session_expired' : 'account_switch';
        void retire(reason).catch(() => {});
      });
    }, { once: true });
    active = session;
    return session;
  }

  function activate(session: Session, service: SourceService) {
    if (session.ready) return session.ready;
    session.ready = serialize(async () => {
      await flushRevocations();
      if (session.signal.aborted) throw canceled();
      // Wait for an already-sent activation before sending a subsequent revocation.
      await service.activateScope(session.account, AbortSignal.timeout(5_000));
    }).catch(error => {
      session.ready = undefined;
      throw error;
    });
    return session.ready;
  }

  async function scoped<T>(
    session: Session, service: SourceService, signal: AbortSignal,
    work: (account: ActiveAccount, signal: AbortSignal) => Promise<T>,
  ): Promise<T> {
    await activate(session, service);
    if (signal.aborted) throw canceled();
    let result: T;
    try {
      result = await work(session.account, signal);
    } catch (error) {
      if (signal.aborted) throw canceled();
      if (!(error instanceof LocalIngestionError) || error.code !== 'account_scope_inactive') throw error;
      // Flask stores scopes in memory. An inactive scope rejection happens before the mutation.
      session.ready = undefined;
      await activate(session, service);
      if (signal.aborted) throw canceled();
      result = await work(session.account, signal);
    }
    if (signal.aborted || active !== session) throw canceled();
    return result;
  }

  async function runScoped<T>(work: (account: ActiveAccount, signal: AbortSignal) => Promise<T>,
    options: { signal?: AbortSignal; generation?: number } = {}) {
    const session = current();
    if (options.generation !== undefined && options.generation !== session.generation) throw canceled();
    if (!service) throw new LocalIngestionError('local_service_unreachable');
    const operation = options.signal ? AbortSignal.any([session.signal, options.signal]) : session.signal;
    const value = await scoped(session, service, operation, work);
    return { generation: session.generation, value };
  }

  async function syncMaterial(courseId: string, documentId: string, signal?: AbortSignal) {
    let session: Session;
    try {
      session = current();
    } catch (error) {
      if (error instanceof LocalIngestionError && error.code === 'source_cache_busy') {
        return { generation, outcome: 'canceled' } as const;
      }
      if (!(error instanceof BrightspaceError) || error.code !== 'session_expired') throw error;
      return { generation, outcome: 'rejected', code: 'session_expired', action: 'reconnect',
        message: 'Reconnect to Brightspace and sync again.' } as const;
    }
    const operation = signal ? AbortSignal.any([session.signal, signal]) : session.signal;
    const result = await syncDocument({
      account: session.account, courseId, documentId, brightspace: client, signal: operation,
      localApi: {
        ingest: (account, pdf, uploadSignal) => {
          if (!service) throw new LocalIngestionError('local_service_unreachable');
          return scoped(session, service, uploadSignal, () => service.ingest(account, pdf, uploadSignal));
        },
      },
    });
    const state = client.getConnectionState();
    if (state.state === 'session_expired' && state.account_id === session.account.accountId) {
      return { generation: session.generation, outcome: 'rejected', code: 'session_expired', action: 'reconnect',
        message: 'Reconnect to Brightspace and sync again.' } as const;
    }
    if (operation.aborted || active !== session) return { generation: session.generation, outcome: 'canceled' } as const;
    if (result.outcome === 'rejected' && ['document_unavailable', 'resource_unavailable', 'access_denied'].includes(result.code) && service) {
      try {
        await scoped(session, service, operation,
          (account, requestSignal) => service.markSourceUnavailable(account, courseId, documentId, requestSignal));
      } catch {
        // The failed live check still blocks review even if the service is offline.
        if (operation.aborted || active !== session) return { generation: session.generation, outcome: 'canceled' } as const;
      }
    }
    return { generation: session.generation, ...result };
  }

  async function checkSources(courseId: string, sources: readonly { document_id: string; source_revision: string }[], signal?: AbortSignal):
    Promise<{ generation: number; valid: true } | { generation: number; valid: false; result: DocumentSyncResult }> {
    const initial = generation;
    const references = new Map(sources.map(source => [source.document_id, source.source_revision]));
    if (references.size === 0 || sources.some(source => references.get(source.document_id) !== source.source_revision)) {
      return { generation: initial, valid: false, result: refreshRequired() };
    }
    for (const [documentId, revision] of references) {
      const result = await syncMaterial(courseId, documentId, signal);
      if (result.outcome === 'rejected' && result.code === 'session_expired') return { generation: initial, valid: false, result };
      if (initial !== generation || signal?.aborted) return { generation: initial, valid: false, result: { outcome: 'canceled' } };
      if (result.outcome === 'canceled' || result.outcome === 'rejected') return { generation: initial, valid: false, result };
      if (result.source_revision !== revision) return { generation: initial, valid: false, result: refreshRequired() };
    }
    return { generation: initial, valid: true };
  }

  function refreshRequired(): DocumentSyncResult {
    return { outcome: 'rejected', code: 'preview_refresh_required', action: 'refresh_materials',
      message: 'The source changed. Refresh materials and create a new preview.' };
  }

  return {
    generation: () => generation,
    isCurrent: (marker: number) => active?.generation === marker && !active.signal.aborted,
    retire,
    observeConnection() {
      if (clearing || client.getConnectionState().state !== 'connected') return;
      const session = current();
      if (service) void activate(session, service).catch(() => {});
    },
    runScoped,
    syncMaterial,
    checkSources,
    async clearCache() {
      const session = current();
      if (!service) throw new LocalIngestionError('local_service_unreachable');
      const browserSignal = client.getSessionSignal(session.account.accountId);
      clearing = true;
      ++generation;
      session.controller.abort();
      let cleared = false;
      try {
        await serialize(async () => {
          await flushRevocations();
          if (active !== session || browserSignal.aborted) throw canceled();
          await service.activateScope(session.account, AbortSignal.timeout(5_000));
          if (active !== session || browserSignal.aborted) throw canceled();
          await service.clearSourceCache(session.account, browserSignal);
        });
        if (active !== session || browserSignal.aborted) throw canceled();
        cleared = true;
      } finally {
        clearing = false;
        if (active === session) void retire(cleared ? undefined : 'account_switch').catch(() => {});
      }
    },
    async listIndexed(courseId: string) {
      if (!service) throw new LocalIngestionError('local_service_unreachable');
      return runScoped((account, signal) => service.listIndexed(account, courseId, signal));
    },
    async markCourseUnavailable(courseId: string) {
      if (!service) return;
      await runScoped((account, signal) => service.markSourceUnavailable(account, courseId, undefined, signal));
    },
  };
}
