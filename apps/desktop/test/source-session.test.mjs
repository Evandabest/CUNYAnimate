import assert from 'node:assert/strict';
import { test } from 'node:test';
import { BrightspaceError } from '@cunyanimate/brightspace';
import { createLocalIngestionClient, LocalIngestionError } from '../src/main/document-sync.mts';
import { createSourceSession } from '../src/main/source-session.mts';

function setup() {
  let controller;
  let state;
  let revision = 'revision-one';
  let denied = false;
  const scopes = new Map();
  const events = [];
  const client = {
    getConnectionState: () => state,
    getSessionSignal(accountId) {
      assert.equal(accountId, state.account_id);
      return controller.signal;
    },
    async downloadDocument(course, document) {
      if (denied) throw new BrightspaceError('access_denied', 'Fixture denied.');
      const bytes = Buffer.from('%PDF-1.4 fixture');
      return {
        bytes,
        metadata: {
          contract_version: '1.0.0', course_id: course, document_id: document, account_id: state.account_id,
          title: 'Synthetic PDF', source_link: 'https://example.invalid/fixture.pdf',
          source_revision: revision, size_bytes: bytes.length,
        },
      };
    },
  };
  const service = {
    async activateScope(account) {
      events.push(['activate', account.accountId, account.scopeToken]);
      scopes.set(account.accountId, account.scopeToken);
    },
    async invalidateScope(account, reason) {
      events.push(['invalidate', account, reason]);
      scopes.delete(account);
    },
    async clearSourceCache(account) {
      assert.equal(scopes.get(account.accountId), account.scopeToken);
      events.push(['clear', account.accountId]);
      scopes.delete(account.accountId);
    },
    async markSourceUnavailable(account, course, document) {
      assert.equal(scopes.get(account.accountId), account.scopeToken);
      events.push(['unavailable', account.accountId, course, document]);
    },
    async ingest(account, { metadata }) {
      assert.equal(scopes.get(account.accountId), account.scopeToken);
      return {
        contract_version: '1.0.0', course_id: metadata.course_id, document_id: metadata.document_id,
        source_revision: metadata.source_revision, content_hash: 'fixture-hash',
        outcome: 'indexed', page_count: 1, chunk_count: 1,
      };
    },
  };
  const session = createSourceSession(client, service);
  function connect(account) {
    controller?.abort();
    controller = new AbortController();
    state = { state: 'connected', account_id: account };
    session.observeConnection();
  }
  connect('account-a');
  return {
    session, client, service, scopes, events, connect,
    deny: () => { denied = true; },
    changeRevision: () => { revision = 'revision-two'; },
    expire() { state.state = 'session_expired'; controller.abort(); },
  };
}

test('revokes account A and drops its late ingestion reply after switching to B', async () => {
  const { session, service, scopes, connect, events } = setup();
  const sent = Promise.withResolvers();
  const released = Promise.withResolvers();
  const realIngest = service.ingest;
  service.ingest = async (account, pdf, signal) => {
    const response = await realIngest(account, pdf);
    sent.resolve(signal);
    await released.promise;
    return response;
  };
  const old = session.syncMaterial('course', 'file');
  const signal = await sent.promise;
  const oldGeneration = session.generation();
  await session.retire('account_switch');
  connect('account-b');
  const newAccount = await session.runScoped(async account => account.accountId);
  assert.equal(newAccount.value, 'account-b');
  assert.notEqual(newAccount.generation, oldGeneration);
  await assert.rejects(session.runScoped(() => assert.fail('An obsolete preview reached the new session.'),
    { generation: oldGeneration }), { code: 'canceled' });
  assert.equal(signal.aborted, true);
  released.resolve();
  assert.deepEqual(await old, { generation: oldGeneration, outcome: 'canceled' });
  assert.equal(scopes.has('account-a'), false);
  assert.deepEqual(events.map(event => event.slice(0, 2)),
    [['activate', 'account-a'], ['invalidate', 'account-a'], ['activate', 'account-b']]);
});

test('revokes an expired scope and reactivates a connected scope once after a restart', async () => {
  const { session, scopes, events, expire, connect } = setup();
  const read = account => {
    if (scopes.get(account.accountId) !== account.scopeToken) throw new LocalIngestionError('account_scope_inactive');
    return Promise.resolve(account.scopeToken);
  };
  const before = await session.runScoped(read);
  scopes.clear();
  assert.deepEqual(await session.runScoped(read), before);
  assert.equal(events.filter(([action]) => action === 'activate').length, 2);
  expire();
  const refusal = await session.syncMaterial('course', 'file');
  assert.equal(refusal.code, 'session_expired');
  assert.equal(refusal.action, 'reconnect');
  connect('account-a');
  assert.notEqual((await session.runScoped(read)).value, before.value);
  assert.deepEqual(events.find(([action]) => action === 'invalidate'), ['invalidate', 'account-a', 'session_expired']);
});

test('checks downloaded revisions and removes denied sources before review or approval', async () => {
  const { session, changeRevision, deny, events } = setup();
  const references = [{ document_id: 'file', source_revision: 'revision-one' }];
  assert.equal((await session.checkSources('course', references)).valid, true);
  changeRevision();
  const stale = await session.checkSources('course', references);
  assert.equal(stale.valid, false);
  assert.equal(stale.result.code, 'preview_refresh_required');
  deny();
  const denied = await session.checkSources('course', references);
  assert.equal(denied.valid, false);
  assert.equal(denied.result.code, 'access_denied');
  assert.equal(denied.result.action, 'refresh_materials');
  assert.deepEqual(events.at(-1), ['unavailable', 'account-a', 'course', 'file']);
});

test('clearing the cache rotates the scope and fences late results', async () => {
  const { session, service, scopes, events } = setup();
  const before = await session.runScoped(async account => account.scopeToken);
  const sent = Promise.withResolvers();
  const release = Promise.withResolvers();
  const clear = service.clearSourceCache;
  service.clearSourceCache = async account => {
    sent.resolve();
    await release.promise;
    await clear(account);
  };
  const clearing = session.clearCache();
  await sent.promise;
  assert.equal((await session.syncMaterial('course', 'file')).outcome, 'canceled');
  release.resolve();
  await clearing;
  assert.deepEqual(events.at(-1), ['clear', 'account-a']);
  assert.equal(scopes.has('account-a'), false);
  const next = await session.runScoped(async account => account.scopeToken);
  assert.notEqual(next.generation, before.generation);
  assert.notEqual(next.value, before.value);
});

test('scope invalidation and cache clear send fixed local payloads', async () => {
  const seen = [];
  const api = createLocalIngestionClient('http://127.0.0.1:8750', 'synthetic-local', async (url, init) => {
    seen.push([url.pathname, new Headers(init.headers), JSON.parse(init.body)]);
    return Response.json({});
  });
  await api.invalidateScope('account-a', 'sign_out');
  await api.clearSourceCache({ accountId: 'account-a', scopeToken: 'synthetic-scope' }, new AbortController().signal);
  assert.deepEqual(seen.map(([path, , body]) => [path, body]), [
    ['/v1/account-scope', { contract_version: '1.0.0', action: 'invalidate', account_id: 'account-a', reason: 'sign_out' }],
    ['/v1/source-cache', { contract_version: '1.0.0', action: 'clear' }],
  ]);
  assert.equal(seen[0][1].get('authorization'), 'Bearer synthetic-local');
  assert.equal(seen[1][1].get('x-account-scope'), 'synthetic-scope');
  assert.equal(seen[1][1].has('cookie'), false);
});
