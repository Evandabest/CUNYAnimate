import { BrightspaceError, type BrightspaceClient } from '@cunyanimate/brightspace';

const contractVersion = '1.0.0';
const defaultMaxPdfBytes = 25 * 1024 * 1024;

type BrightspaceDownload = Pick<BrightspaceClient<unknown>, 'getSessionSignal' | 'downloadDocument'>;
type Download = Awaited<ReturnType<BrightspaceDownload['downloadDocument']>>;
type SourceMetadata = Download['metadata'];
export type ActiveAccount = { accountId: string; scopeToken: string };
export type ScopeInvalidation = 'sign_out' | 'session_expired' | 'account_switch' | 'shutdown';

type IngestionResult = {
  contract_version: typeof contractVersion;
  course_id: string;
  document_id: string;
  source_revision: string;
  content_hash: string;
  outcome: 'indexed' | 'updated' | 'unchanged';
  page_count: number;
  chunk_count: number;
};

type IngestionClient = {
  ingest(account: ActiveAccount, document: Download, signal: AbortSignal): Promise<IngestionResult>;
};

type Recovery = 'reconnect' | 'refresh_materials' | 'choose_another_pdf' | 'restart_service' | 'retry';
export type DocumentSyncResult = IngestionResult
  | { outcome: 'canceled' }
  | { outcome: 'rejected'; code: string; action: Recovery; message: string };

function rejected(code: string, action: Recovery, message: string): DocumentSyncResult {
  return { outcome: 'rejected', code, action, message };
}

function downloadFailure(error: unknown, signal?: AbortSignal): DocumentSyncResult {
  const code = error instanceof BrightspaceError ? error.code : 'download_failed';
  if (code === 'canceled' || (signal?.aborted && code !== 'session_expired')) return { outcome: 'canceled' };
  switch (code) {
    case 'session_expired':
      return rejected(code, 'reconnect', 'Reconnect to Brightspace and sync again.');
    case 'access_denied':
    case 'resource_unavailable':
    case 'document_unavailable':
    case 'invalid_id':
      return rejected(code, 'refresh_materials', 'Refresh Brightspace materials and select an available PDF.');
    case 'invalid_pdf':
    case 'file_too_large':
      return rejected(code, 'choose_another_pdf', 'Select a readable PDF within the download size limit.');
    default:
      return rejected(code, 'retry', 'The Brightspace download did not finish. Try syncing again.');
  }
}

function ingestionFailure(error: unknown): DocumentSyncResult {
  const code = error instanceof LocalIngestionError ? error.code : 'ingestion_failed';
  switch (code) {
    case 'account_scope_inactive':
    case 'account_scope_mismatch':
      return rejected(code, 'reconnect', 'Reconnect to activate the local account scope and sync again.');
    case 'unauthorized':
      return rejected(code, 'restart_service', 'Restart the local service connection and sync again.');
    case 'pdf_too_large':
    case 'pdf_too_many_pages':
      return rejected(code, 'choose_another_pdf', 'Select a smaller PDF.');
    case 'pdf_malformed':
    case 'pdf_encrypted':
    case 'pdf_image_only':
      return rejected(code, 'choose_another_pdf', 'Select an unlocked PDF with readable text.');
    case 'revision_conflict':
    case 'source_cache_changed':
    case 'invalid_request':
      return rejected(code, 'refresh_materials', 'Refresh Brightspace materials and sync the current PDF.');
    default:
      return rejected(code, 'retry', 'The local service could not confirm indexing. Try syncing again.');
  }
}

export async function syncDocument(options: {
  account: ActiveAccount;
  courseId: string;
  documentId: string;
  brightspace: BrightspaceDownload;
  localApi: IngestionClient;
  signal?: AbortSignal;
  maxPdfBytes?: number;
}): Promise<DocumentSyncResult> {
  const { account, courseId, documentId, brightspace, localApi, maxPdfBytes = defaultMaxPdfBytes } = options;
  if (options.signal?.aborted) return { outcome: 'canceled' };
  let signal: AbortSignal | undefined;
  let pdf: Download;
  try {
    const session = brightspace.getSessionSignal(account.accountId);
    signal = options.signal ? AbortSignal.any([session, options.signal]) : session;
    signal.throwIfAborted();
    pdf = await brightspace.downloadDocument(courseId, documentId, signal, maxPdfBytes);
    signal.throwIfAborted();
  } catch (error) {
    return options.signal?.aborted ? { outcome: 'canceled' } : downloadFailure(error, signal);
  }

  const { metadata, bytes } = pdf;
  if (metadata.account_id !== account.accountId || metadata.course_id !== courseId || metadata.document_id !== documentId) {
    return rejected('source_mismatch', 'refresh_materials', 'The selected PDF changed. Refresh Brightspace materials.');
  }
  if (bytes.byteLength > maxPdfBytes) {
    return rejected('file_too_large', 'choose_another_pdf', 'Select a smaller PDF.');
  }

  try {
    const result = await localApi.ingest(account, pdf, signal);
    return signal.aborted ? { outcome: 'canceled' } : result;
  } catch (error) {
    return signal.aborted ? { outcome: 'canceled' } : ingestionFailure(error);
  }
}

export class LocalIngestionError extends Error {
  readonly code: string;

  constructor(code: string) {
    super(code);
    this.code = code;
  }
}

function uploadMetadata(metadata: SourceMetadata, size_bytes: number): SourceMetadata {
  return {
    contract_version: contractVersion,
    account_id: metadata.account_id,
    course_id: metadata.course_id,
    document_id: metadata.document_id,
    title: metadata.title,
    source_link: metadata.source_link,
    source_revision: metadata.source_revision,
    size_bytes,
    ...(metadata.revision_hint !== undefined ? { revision_hint: metadata.revision_hint } : {}),
  };
}

function ingestionResult(value: unknown, source: SourceMetadata): IngestionResult {
  const body = value as Partial<IngestionResult> | null;
  if (body?.contract_version !== contractVersion || body.course_id !== source.course_id || body.document_id !== source.document_id
      || typeof body.source_revision !== 'string' || !body.source_revision || typeof body.content_hash !== 'string'
      || !body.content_hash || typeof body.page_count !== 'number' || !Number.isSafeInteger(body.page_count) || body.page_count < 1
      || typeof body.chunk_count !== 'number' || !Number.isSafeInteger(body.chunk_count) || body.chunk_count < 1) {
    throw new LocalIngestionError('invalid_ingestion_response');
  }
  const { outcome, source_revision, content_hash, page_count, chunk_count } = body;
  if (outcome !== 'unchanged' && ((outcome !== 'indexed' && outcome !== 'updated') || source_revision !== source.source_revision)) {
    throw new LocalIngestionError('invalid_ingestion_response');
  }
  return {
    contract_version: contractVersion, course_id: body.course_id, document_id: body.document_id, outcome,
    source_revision, content_hash, page_count, chunk_count,
  };
}

export function createLocalIngestionClient(origin: string, token: string, fetcher: typeof fetch = fetch) {
  const base = new URL(origin);
  if (base.protocol !== 'http:' || !['127.0.0.1', '[::1]'].includes(base.hostname)
      || base.href !== base.origin + '/' || !token) {
    throw new Error('Document sync requires an authenticated loopback service.');
  }

  async function request(method: 'GET' | 'POST', path: string, body: BodyInit | undefined, headers: Record<string, string>, signal?: AbortSignal): Promise<unknown> {
    const timeout = AbortSignal.timeout(60_000);
    const operation = signal ? AbortSignal.any([signal, timeout]) : timeout;
    operation.throwIfAborted();
    let response: Response;
    try {
      response = await fetcher(new URL(path, base), {
        method, headers: { ...headers, Authorization: `Bearer ${token}`, Accept: 'application/json' },
        body, signal: operation, redirect: 'error',
      });
    } catch {
      throw new LocalIngestionError('local_service_unreachable');
    }
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      const code = data?.error?.code;
      throw new LocalIngestionError(typeof code === 'string' && /^[a-z][a-z0-9_]{0,63}$/.test(code) ? code : 'ingestion_failed');
    }
    return data;
  }

  function post(path: string, body: BodyInit | undefined, headers: Record<string, string>, signal?: AbortSignal) {
    return request('POST', path, body, headers, signal);
  }

  return {
    async activateScope(account: ActiveAccount, signal?: AbortSignal): Promise<void> {
      await post('/v1/account-scope', JSON.stringify({
        contract_version: contractVersion, action: 'activate', account_id: account.accountId, scope_token: account.scopeToken,
      }), { 'Content-Type': 'application/json' }, signal);
    },
    async invalidateScope(accountId: string, reason: ScopeInvalidation): Promise<void> {
      await post('/v1/account-scope', JSON.stringify({
        contract_version: contractVersion, action: 'invalidate', account_id: accountId, reason,
      }), { 'Content-Type': 'application/json' }, AbortSignal.timeout(5_000));
    },
    async clearSourceCache(account: ActiveAccount, signal: AbortSignal): Promise<void> {
      await post('/v1/source-cache', JSON.stringify({
        contract_version: contractVersion, action: 'clear',
      }), { 'Content-Type': 'application/json', 'X-Account-Scope': account.scopeToken }, signal);
    },
    async markSourceUnavailable(account: ActiveAccount, courseId: string, documentId: string | undefined, signal: AbortSignal): Promise<void> {
      await post('/v1/source-cache', JSON.stringify({
        contract_version: contractVersion, action: 'unavailable', course_id: courseId,
        ...(documentId !== undefined && { document_id: documentId }),
      }), { 'Content-Type': 'application/json', 'X-Account-Scope': account.scopeToken }, signal);
    },
    async ingest(account: ActiveAccount, pdf: Download, signal: AbortSignal): Promise<IngestionResult> {
      signal.throwIfAborted();
      const metadata = uploadMetadata(pdf.metadata, pdf.bytes.byteLength);
      const form = new FormData();
      form.set('metadata', JSON.stringify(metadata));
      form.set('file', new Blob([Buffer.from(pdf.bytes)], { type: 'application/pdf' }), 'document.pdf');
      const result = await post('/v1/documents', form, { 'X-Account-Scope': account.scopeToken }, signal);
      return ingestionResult(result, metadata);
    },
    preview(account: ActiveAccount, courseId: string, documentId: string | undefined, question: string, signal: AbortSignal) {
      return post('/v1/previews', JSON.stringify({
        contract_version: contractVersion, course_id: courseId, document_id: documentId, question,
      }), { 'Content-Type': 'application/json', 'X-Account-Scope': account.scopeToken }, signal);
    },
    createJob(account: ActiveAccount, previewId: string, courseId: string, signal: AbortSignal) {
      return post('/v1/jobs', JSON.stringify({ contract_version: contractVersion, preview_id: previewId, course_id: courseId }),
        { 'Content-Type': 'application/json', 'X-Account-Scope': account.scopeToken }, signal);
    },
    getJob(account: ActiveAccount, jobId: string, signal: AbortSignal) {
      return request('GET', `/v1/jobs/${encodeURIComponent(jobId)}`, undefined, { 'X-Account-Scope': account.scopeToken }, signal);
    },
    cancelJob(account: ActiveAccount, jobId: string, signal: AbortSignal) {
      return post(`/v1/jobs/${encodeURIComponent(jobId)}/cancel`, undefined, { 'X-Account-Scope': account.scopeToken }, signal);
    },
    retryJob(account: ActiveAccount, jobId: string, signal: AbortSignal) {
      return post(`/v1/jobs/${encodeURIComponent(jobId)}/retry`, undefined, { 'X-Account-Scope': account.scopeToken }, signal);
    },
  };
}
