import { createHash } from 'node:crypto';

const contract_version = '1.0.0' as const;

export class BrightspaceError extends Error {
  readonly code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = 'BrightspaceError';
    this.code = code;
  }
}

export interface BrowserSession<S> {
  signIn(signal: AbortSignal): Promise<S>;
  /** `refreshed` receives the snapshot whenever Brightspace rotates its cookies, so it can be saved. */
  open(snapshot: S, refreshed?: (snapshot: S) => void): Promise<typeof fetch>;
}

export interface SessionStore<S> {
  load(): Promise<S | null>;
  save(snapshot: S): Promise<void>;
  clear(): Promise<void>;
}

type ConnectionState = {
  contract_version: typeof contract_version;
  state: 'signed_out' | 'signing_in' | 'connected' | 'session_expired' | 'error';
  account_id: string | null;
  updated_at: string;
  error?: { code: string; message: string };
};

type Course = {
  courseId: string;
  title: string;
  code: string | null;
  sourceUrl: string | null;
  canAccess: boolean;
  /** CA-706: current-term courses are shown by default; archived ones on request. */
  status: 'current' | 'archived';
};

// CUNY course names start with the term, e.g. "2026 FA [1] CSC 30400 ...". End of each term, as month (0-based) and day.
const TERM_ENDS: Record<string, [number, number]> = { WI: [0, 31], SP: [4, 31], SU: [7, 31], FA: [11, 31] };
const TERM_GRACE_DAYS = 21;

/** Classify an enrollment as current or archived from Brightspace's access dates and, failing those, the CUNY term in its name. */
export function courseStatus(access: Record<string, unknown>, name: string, now = Date.now()): 'current' | 'archived' {
  if (access.IsActive === false) return 'archived';
  const end = typeof access.EndDate === 'string' ? Date.parse(access.EndDate) : NaN;
  if (!Number.isNaN(end)) return end < now ? 'archived' : 'current';
  const term = /^\s*(\d{4})\s+(WI|SP|SU|FA)\b/i.exec(name);
  if (term) {
    const [month, day] = TERM_ENDS[term[2].toUpperCase()];
    const ends = Date.UTC(Number(term[1]), month, day) + TERM_GRACE_DAYS * 86_400_000;
    if (ends < now) return 'archived';
  }
  return 'current';
}

type Document = {
  courseId: string;
  documentId: string;
  title: string;
  modulePath: string[];
  sourceUrl: string;
  revisionHint: string | null;
  sizeBytes: null;
};

type ActiveSession = { accountId: string; fetch: typeof fetch; signal: AbortSignal };

function malformed(): never {
  throw new BrightspaceError('invalid_response', 'Brightspace returned unexpected data.');
}

function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return malformed();
  return value as Record<string, unknown>;
}

function array(value: unknown): unknown[] {
  return Array.isArray(value) ? value : malformed();
}

function title(value: unknown): string {
  return typeof value === 'string' && value.trim() ? value : malformed();
}

function id(value: unknown): string {
  if (typeof value === 'number' && Number.isSafeInteger(value) && value >= 0) return String(value);
  if (typeof value === 'string' && /^\d+$/.test(value)) return value;
  return malformed();
}

function routeId(value: string): string {
  if (!/^\d+$/.test(value)) throw new BrightspaceError('invalid_id', 'Select a valid Brightspace item.');
  return value;
}

function expired() {
  return new BrightspaceError('session_expired', 'Reconnect to Brightspace.');
}

function fixedError(error: unknown, code: string, message: string): BrightspaceError {
  return error instanceof BrightspaceError ? error : new BrightspaceError(code, message);
}

export class BrightspaceClient<S> {
  readonly origin: string;
  readonly lpVersion: string;
  readonly leVersion: string;
  private readonly browser: BrowserSession<S>;
  private readonly store: SessionStore<S>;
  private readonly keepAliveMs: number;
  private lifetime = new AbortController();
  private active: ActiveSession | null = null;
  private changing = false;
  private disconnecting: Promise<void> | null = null;
  private pending: Promise<ConnectionState> | null = null;
  private state: ConnectionState = {
    contract_version, state: 'signed_out', account_id: null, updated_at: new Date().toISOString(),
  };

  constructor(options: {
    origin: string;
    lpVersion?: string;
    leVersion?: string;
    browser: BrowserSession<S>;
    store: SessionStore<S>;
    /** How often a connected session is touched so Brightspace's idle timeout does not end it; 0 disables. */
    keepAliveMs?: number;
  }) {
    const url = new URL(options.origin);
    if (url.protocol !== 'https:' || url.username || url.password || url.href !== url.origin + '/') {
      throw new Error('Brightspace requires an HTTPS tenant origin.');
    }
    this.origin = url.origin;
    this.lpVersion = options.lpVersion ?? '1.49';
    this.leVersion = options.leVersion ?? '1.82';
    if (![this.lpVersion, this.leVersion].every(version => /^\d+\.\d+$/.test(version))) {
      throw new Error('Invalid Brightspace API version.');
    }
    this.browser = options.browser;
    this.store = options.store;
    this.keepAliveMs = options.keepAliveMs ?? 10 * 60_000;
  }

  getConnectionState(): ConnectionState {
    return structuredClone(this.state);
  }

  getSessionSignal(accountId: string): AbortSignal {
    const active = this.requireSession();
    if (active.accountId !== accountId) throw expired();
    return active.signal;
  }

  restore(): Promise<ConnectionState> {
    return this.active ? Promise.resolve(this.getConnectionState()) : this.startSession(false);
  }

  connect(): Promise<ConnectionState> {
    return this.startSession(true);
  }

  disconnect(): Promise<void> {
    if (this.disconnecting) return this.disconnecting;
    this.lifetime.abort();
    this.active = null;
    this.update('signed_out');
    this.disconnecting = (async () => {
      await this.pending?.catch(() => {});
      try {
        await this.store.clear();
      } catch {
        const error = new BrightspaceError('storage_error', 'Could not clear the saved Brightspace session.');
        this.update('error', null, error);
        throw error;
      }
    })().finally(() => { this.disconnecting = null; });
    return this.disconnecting;
  }

  async listCourses(): Promise<Course[]> {
    const active = this.requireSession();
    return this.withSession(active, () => this.readCourses(active.fetch, active.signal));
  }

  async listDocuments(courseId: string, signal?: AbortSignal): Promise<Document[]> {
    const active = this.requireSession();
    const course = routeId(courseId);
    const operation = signal ? AbortSignal.any([signal, active.signal]) : active.signal;
    return this.withSession(active, async () => {
      const path = this.path('le', `${course}/content/toc`);
      const result = object(await this.json(active.fetch, path, operation));
      const documents: Document[] = [];
      const visit = (modules: unknown[], parents: string[]) => {
        if (parents.length > 100) return malformed();
        for (const value of modules) {
          const module = object(value);
          const modulePath = [...parents, title(module.Title)];
          for (const entry of array(module.Topics ?? [])) {
            const topic = object(entry);
            const topicId = id(topic.TopicId);
            const name = title(topic.Title);
            const sourceUrl = this.sourceUrl(topic.Url);
            if (topic.IsBroken === true || (topic.ActivityType ?? topic.TopicType) !== 1) continue;
            if (!/\.pdf$/i.test(name) && !(sourceUrl && /\.pdf$/i.test(new URL(sourceUrl).pathname))) continue;
            documents.push({
              courseId, documentId: topicId, title: name, modulePath,
              sourceUrl: sourceUrl ?? new URL(`/d2l/le/content/${course}/viewContent/${topicId}/View`, this.origin).href,
              revisionHint: typeof topic.LastModifiedDate === 'string' ? topic.LastModifiedDate : null,
              sizeBytes: null,
            });
          }
          visit(array(module.Modules ?? []), modulePath);
        }
      };
      visit(array(result.Modules), []);
      return documents;
    });
  }

  /** Downloads a content-topic PDF. There is no size cap unless the caller passes maxBytes. */
  async downloadDocument(courseId: string, documentId: string, signal?: AbortSignal, maxBytes?: number) {
    if (maxBytes !== undefined && (!Number.isSafeInteger(maxBytes) || maxBytes < 1)) throw new RangeError('Invalid PDF size limit.');
    const active = this.requireSession();
    const course = routeId(courseId);
    const topic = routeId(documentId);
    const operation = signal ? AbortSignal.any([signal, active.signal]) : active.signal;
    return this.withSession(active, async () => {
      const documents = await this.listDocuments(course, operation);
      const document = documents.find(item => item.documentId === topic);
      if (!document) throw new BrightspaceError('document_unavailable', 'Select an available PDF in Brightspace.');
      const url = this.path('le', `${course}/content/topics/${topic}/file`);
      const response = await this.request(active.fetch, url, operation, true);
      const bytes = await readPdf(response, operation, maxBytes ?? Number.POSITIVE_INFINITY);
      assertRunning(operation);
      const revisionHint = response.headers.get('etag') ?? response.headers.get('last-modified') ?? document.revisionHint;
      return {
        bytes,
        metadata: {
          contract_version, account_id: active.accountId, course_id: course, document_id: topic,
          title: document.title, source_link: document.sourceUrl,
          source_revision: createHash('sha256').update(bytes).digest('hex'),
          size_bytes: bytes.byteLength,
          ...(revisionHint ? { revision_hint: revisionHint } : {}),
        },
      };
    });
  }

  private startSession(interactive: boolean): Promise<ConnectionState> {
    if (this.changing || this.disconnecting) {
      return Promise.reject(new BrightspaceError('connection_busy', 'A Brightspace connection change is already in progress.'));
    }
    this.changing = true;
    this.lifetime.abort();
    this.lifetime = new AbortController();
    this.active = null;
    const signal = this.lifetime.signal;
    if (interactive) this.update('signing_in');
    this.pending = this.openSession(interactive, signal).finally(() => {
      this.changing = false;
      this.pending = null;
    });
    return this.pending;
  }

  private async openSession(interactive: boolean, signal: AbortSignal): Promise<ConnectionState> {
    try {
      const snapshot = interactive ? await this.browser.signIn(signal) : await this.store.load();
      assertRunning(signal);
      if (snapshot === null) return this.update('signed_out');
      let latest: S = snapshot;
      let confirmed = !interactive;
      const fetcher = await this.browser.open(snapshot, (next) => {
        // Keep the saved session in step with cookies Brightspace rotates; a failed save only costs a sign-in later.
        latest = next;
        if (confirmed && !signal.aborted) void this.store.save(next).catch(() => {});
      });
      const identity = object(await this.json(fetcher, this.path('lp', 'users/whoami'), signal));
      const accountId = createHash('sha256').update(`${this.origin}\n${id(identity.Identifier)}`).digest('hex');
      await this.readCourses(fetcher, signal);
      assertRunning(signal);
      if (interactive) await this.store.save(latest);
      confirmed = true;
      assertRunning(signal);
      this.active = { accountId, fetch: fetcher, signal };
      this.keepAlive(this.active);
      return this.update('connected', accountId);
    } catch (cause) {
      if (signal.aborted) throw canceled();
      const error = fixedError(cause, 'connection_failed', 'Could not connect to Brightspace.');
      if (error.code === 'canceled') this.update('signed_out');
      else this.update(error.code === 'session_expired' ? 'session_expired' : 'error', null, error);
      throw error;
    }
  }

  private keepAlive(active: ActiveSession) {
    if (!this.keepAliveMs) return;
    const timer = setInterval(() => {
      if (this.active !== active) {
        clearInterval(timer);
        return;
      }
      void this.withSession(active, () => this.json(active.fetch, this.path('lp', 'users/whoami'), active.signal)).catch(() => {});
    }, this.keepAliveMs);
    (timer as { unref?: () => void }).unref?.();
    active.signal.addEventListener('abort', () => clearInterval(timer), { once: true });
  }

  private update(state: ConnectionState['state'], account_id: string | null = null, error?: BrightspaceError) {
    this.state = {
      contract_version, state, account_id, updated_at: new Date().toISOString(),
      ...(error ? { error: { code: error.code, message: error.message } } : {}),
    };
    return this.getConnectionState();
  }

  private requireSession(): ActiveSession {
    if (!this.active) throw expired();
    return this.active;
  }

  private async withSession<T>(active: ActiveSession, work: () => Promise<T>): Promise<T> {
    try {
      const value = await work();
      assertRunning(active.signal);
      return value;
    } catch (error) {
      if (error instanceof BrightspaceError && error.code === 'session_expired' && this.active === active) {
        this.active = null;
        this.lifetime.abort();
        this.update('session_expired', active.accountId, error);
      }
      throw error;
    }
  }

  private async readCourses(fetcher: typeof fetch, signal: AbortSignal): Promise<Course[]> {
    const courses: Course[] = [];
    const bookmarks = new Set<string>();
    const url = this.path('lp', 'enrollments/myenrollments/');
    url.searchParams.set('orgUnitTypeId', '3');
    for (let page = 0; page < 100; page++) {
      const body = object(await this.json(fetcher, url, signal));
      for (const entry of array(body.Items)) {
        const enrollment = object(entry);
        const org = object(enrollment.OrgUnit);
        const access = object(enrollment.Access);
        if (typeof access.CanAccess !== 'boolean') return malformed();
        courses.push({
          courseId: id(org.Id), title: title(org.Name), code: typeof org.Code === 'string' ? org.Code : null,
          sourceUrl: this.sourceUrl(org.HomeUrl), canAccess: access.CanAccess,
          status: courseStatus(access, typeof org.Name === 'string' ? org.Name : ''),
        });
      }
      const paging = object(body.PagingInfo);
      if (paging.HasMoreItems === false) return courses;
      const bookmark = paging.Bookmark;
      if (paging.HasMoreItems !== true || typeof bookmark !== 'string' || !bookmark || bookmarks.has(bookmark)) break;
      bookmarks.add(bookmark);
      url.searchParams.set('bookmark', bookmark);
    }
    throw new BrightspaceError('invalid_pagination', 'Brightspace did not return a complete course list.');
  }

  private path(product: 'lp' | 'le', path: string): URL {
    return new URL(`/d2l/api/${product}/${product === 'lp' ? this.lpVersion : this.leVersion}/${path}`, this.origin);
  }

  private sourceUrl(value: unknown): string | null {
    if (typeof value !== 'string' || !value.trim()) return null;
    try {
      const url = new URL(value, this.origin);
      return url.protocol === 'https:' && url.origin === this.origin && !url.username && !url.password ? url.href : null;
    } catch {
      return null;
    }
  }

  private async json(fetcher: typeof fetch, url: URL, signal: AbortSignal): Promise<unknown> {
    const response = await this.request(fetcher, url, signal, false);
    try {
      const body = await response.json();
      assertRunning(signal);
      return body;
    } catch {
      assertRunning(signal);
      return malformed();
    }
  }

  private async request(fetcher: typeof fetch, url: URL, signal: AbortSignal, file: boolean) {
    assertRunning(signal);
    let response: Response;
    try {
      response = await fetcher(url, {
        method: 'GET', redirect: 'manual',
        headers: { Accept: file ? 'application/pdf, application/octet-stream' : 'application/json' },
        signal: AbortSignal.any([signal, AbortSignal.timeout(file ? 15 * 60_000 : 30_000)]),
      });
    } catch {
      assertRunning(signal);
      throw new BrightspaceError('network_error', 'Brightspace could not be reached. Try again.');
    }
    const mime = (response.headers.get('content-type') ?? '').toLowerCase();
    const redirect = response.status >= 300 && response.status < 400;
    const location = response.headers.get('location') ?? '';
    let error;
    if (response.status === 401 || (redirect && /login|signin|saml|oauth|sessionexpired/i.test(location)) ||
        (response.ok && !file && mime.includes('text/html'))) error = expired();
    else if (response.status === 403) error = new BrightspaceError('access_denied', 'Brightspace denied access.');
    else if (response.status === 404 || response.status === 410 || (file && redirect)) {
      error = new BrightspaceError(file ? 'document_unavailable' : 'resource_unavailable', 'The Brightspace resource is unavailable.');
    } else if (response.status === 429) error = new BrightspaceError('rate_limited', 'Brightspace is busy. Try again later.');
    else if (!response.ok || (!file && !mime.includes('application/json'))) {
      error = new BrightspaceError('invalid_response', 'Brightspace returned an unexpected response.');
    }
    if (error) {
      await response.body?.cancel().catch(() => {});
      throw error;
    }
    return response;
  }
}

function canceled() {
  return new BrightspaceError('canceled', 'The Brightspace operation was canceled.');
}

function assertRunning(signal: AbortSignal) {
  if (signal.aborted) throw canceled();
}

async function readPdf(response: Response, signal: AbortSignal, maxBytes: number): Promise<Uint8Array> {
  const tooLarge = () => new BrightspaceError('file_too_large', 'Select a PDF within the download size limit.');
  if (Number(response.headers.get('content-length')) > maxBytes) {
    await response.body?.cancel().catch(() => {});
    throw tooLarge();
  }
  if (!response.body) throw new BrightspaceError('document_unavailable', 'Brightspace returned no file.');
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  const abort = () => { void reader.cancel().catch(() => {}); };
  signal.addEventListener('abort', abort, { once: true });
  try {
    for (;;) {
      assertRunning(signal);
      const result = await reader.read();
      assertRunning(signal);
      if (result.done) break;
      size += result.value.byteLength;
      if (size > maxBytes) throw tooLarge();
      chunks.push(result.value);
    }
    const bytes = Buffer.concat(chunks, size);
    if (bytes.subarray(0, 5).toString('ascii') !== '%PDF-') {
      const prefix = bytes.subarray(0, 16_384).toString('utf8');
      if (/sessionexpired|<form[^>]+(?:login|signin)|type=["']password["']/i.test(prefix)) throw expired();
      if (!size) throw new BrightspaceError('document_unavailable', 'Brightspace returned no file.');
      throw new BrightspaceError('invalid_pdf', 'Brightspace did not return a PDF.');
    }
    return bytes;
  } catch (error) {
    await reader.cancel().catch(() => {});
    assertRunning(signal);
    throw fixedError(error, 'download_interrupted', 'The PDF download was interrupted. Try again.');
  } finally {
    signal.removeEventListener('abort', abort);
    reader.releaseLock();
  }
}
