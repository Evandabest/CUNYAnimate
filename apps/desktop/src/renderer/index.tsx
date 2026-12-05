import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { QUESTION_MAX_LENGTH, type ConnectionState, type Course, type CourseDocument, type DesktopApi, type LessonJob, type LessonVideo, type SourcePreview } from '../shared/desktop';
import { LessonJobPanel } from './lesson-job';
import { MaterialPicker } from './material-picker';
import { LessonLibrary } from './lesson-player';

declare global {
  interface Window {
    desktop: DesktopApi;
  }
}

type LoadState<T> = { status: 'loading' } | { status: 'error'; message?: string } | { status: 'ready'; items: T[] };
type PendingConnection = 'refresh' | 'sign-in' | 'sign-out';

interface WorkspaceProps {
  desktop: DesktopApi;
  reconnect: () => void;
}

function Desktop({ desktop }: { desktop: DesktopApi }) {
  const [connection, setConnection] = useState<ConnectionState>();
  const [pending, setPending] = useState<PendingConnection | null>('refresh');
  const [failed, setFailed] = useState(false);
  const connectButton = useRef<HTMLButtonElement>(null);
  const workspaceHeading = useRef<HTMLHeadingElement>(null);
  const moveFocus = useRef(false);
  const operation = useRef(0);
  const fixture = desktop.mode === 'fixture';
  const busy = pending !== null;

  const changeConnection = useCallback(async (action: () => Promise<ConnectionState>, kind: PendingConnection = 'refresh') => {
    const active = ++operation.current;
    setPending(kind);
    setFailed(false);
    if (kind === 'sign-out') setConnection(undefined);
    try {
      const result = await action();
      if (active === operation.current) setConnection(result);
    } catch {
      if (active === operation.current) {
        setConnection(undefined);
        setFailed(true);
      }
    } finally {
      if (active === operation.current) setPending(null);
    }
  }, []);

  const refreshConnection = useCallback(() => {
    void changeConnection(desktop.getConnectionState);
  }, [changeConnection, desktop]);

  const reconnect = useCallback(() => {
    moveFocus.current = true;
    refreshConnection();
  }, [refreshConnection]);

  useEffect(refreshConnection, [refreshConnection]);

  const connected = connection?.state === 'connected';
  const expired = connection?.state === 'session_expired';

  useEffect(() => {
    if (busy || !moveFocus.current) return;
    moveFocus.current = false;
    (connected ? workspaceHeading.current : connectButton.current)?.focus();
  }, [busy, connected]);

  function updateConnection(action: () => Promise<ConnectionState>, kind: PendingConnection) {
    moveFocus.current = true;
    void changeConnection(action, kind);
  }

  return (
    <>
      <header className="app-header">
        <div className="frame header-content">
          <span className="wordmark">CUNYAnimate</span>
          <div className="connection">
            <span role="status" className="connection-status">
              {pending === 'sign-in' ? 'Waiting for sign-in…' : busy ? 'Updating connection…'
                : connected ? (fixture ? 'Sample account connected' : 'Brightspace connected') : 'Disconnected'}
            </span>
            {connected && !fixture && <button className="secondary" disabled={busy}
              onClick={() => updateConnection(desktop.connect, 'sign-in')}>Sign in again</button>}
            {connected && <button className="secondary" disabled={busy} onClick={() => updateConnection(desktop.disconnect, 'sign-out')}>Disconnect</button>}
          </div>
        </div>
      </header>
      <main className="frame">
        <h1 ref={workspaceHeading} tabIndex={-1}>Course workspace</h1>
        {connected ? (
          <ConnectedWorkspace key={connection.account_id} desktop={desktop} reconnect={reconnect} />
        ) : (
          <section className="connection-panel" aria-labelledby="connect-heading">
            <h2 id="connect-heading">{expired ? 'Session expired' : 'Connect to browse courses'}</h2>
            {expired ? (
              <p role="alert">{fixture ? 'Your sample session expired. Reconnect to select a course and submit a question.' : 'Your Brightspace session expired. Sign in again to browse your courses.'}</p>
            ) : connection?.error && <p role="alert">{connection.error.message}</p>}
            {failed && <p role="alert">The connection could not be loaded. Try connecting again.</p>}
            <p>{fixture ? 'Use a sample Brightspace account to choose a course and try a study question.'
              : pending === 'sign-in' ? 'Complete CUNY sign-in in the Brightspace window.'
              : 'Sign in with your CUNY account to browse your courses and available lecture PDFs.'}</p>
            <button ref={connectButton} disabled={busy} onClick={() => updateConnection(desktop.connect, 'sign-in')}>
              {fixture ? (expired ? 'Reconnect sample account' : 'Connect sample account') : (expired ? 'Sign in again' : 'Sign in to Brightspace')}
            </button>
            {!fixture && pending === 'sign-in' && <button className="secondary" onClick={() => updateConnection(desktop.disconnect, 'sign-out')}>Cancel sign-in</button>}
          </section>
        )}
      </main>
    </>
  );
}

type CourseView = 'current' | 'archived' | 'all';

function visibleCourses(items: Course[], view: CourseView) {
  return view === 'all' ? items : items.filter(course => course.status === view);
}

function ConnectedWorkspace({ desktop, reconnect }: WorkspaceProps) {
  const [courses, setCourses] = useState<LoadState<Course>>({ status: 'loading' });
  const [selectedCourse, setSelectedCourse] = useState<Course>();
  const [attempt, setAttempt] = useState(0);
  const [clearingCache, setClearingCache] = useState(false);
  const [cacheStatus, setCacheStatus] = useState<{ message: string; error?: true }>();
  const [lessonsVersion, setLessonsVersion] = useState(0);
  const [courseView, setCourseView] = useState<CourseView>(() => {
    const saved = sessionStorage.getItem('course-view');
    return saved === 'archived' || saved === 'all' ? saved : 'current';
  });
  useEffect(() => { sessionStorage.setItem('course-view', courseView); }, [courseView]);
  const lessonReady = useCallback(() => setLessonsVersion(value => value + 1), []);
  const [draft, setDraft] = useState<{ id: number; question: string }>();
  const regenerate = useCallback((lesson: LessonVideo) => {
    if (courses.status !== 'ready') return;
    const course = courses.items.find(item => item.courseId === lesson.courseId);
    if (!course) return;
    if (courseView !== 'all' && course.status !== courseView) setCourseView('all');
    setSelectedCourse(course);
    setDraft(previous => ({ id: (previous?.id ?? 0) + 1, question: lesson.question }));
  }, [courses, courseView]);
  const courseTitle = useCallback((courseId: string) =>
    courses.status === 'ready' ? courses.items.find(course => course.courseId === courseId)?.title : undefined, [courses]);

  async function clearCache() {
    setClearingCache(true);
    setCacheStatus(undefined);
    try {
      const result = await desktop.clearCachedMaterials();
      if (result.ok) {
        setSelectedCourse(undefined);
        setAttempt(value => value + 1);
        setCacheStatus({ message: 'Cached course materials cleared.' });
      } else if (result.error.code === 'session_expired') reconnect();
      else setCacheStatus({ message: result.error.message, error: true });
    } catch {
      setCacheStatus({ message: 'Could not clear cached course materials. Try again.', error: true });
    } finally {
      setClearingCache(false);
    }
  }
  useEffect(() => {
    let current = true;
    void desktop.listCourses().then((result) => {
      if (!current) return;
      if (result.ok) setCourses({ status: 'ready', items: result.value });
      else if (result.error.code === 'session_expired') reconnect();
      else setCourses({ status: 'error', message: desktop.mode === 'brightspace' ? result.error.message : undefined });
    }).catch(() => { if (current) setCourses({ status: 'error' }); });
    return () => { current = false; };
  }, [desktop, attempt, reconnect]);

  return (
    <>
    <div className="workspace">
      <section className="courses" aria-labelledby="courses-heading">
        <h2 id="courses-heading">Courses</h2>
        {courses.status === 'loading' && <p role="status">Loading courses…</p>}
        {courses.status === 'error' && (
          <>
            <p role="alert">{courses.message ?? 'Could not load your courses.'}</p>
            <button className="secondary" onClick={() => { setCourses({ status: 'loading' }); setAttempt(attempt + 1); }}>Retry courses</button>
          </>
        )}
        {courses.status === 'ready' && courses.items.length > 0 && (
          <div className="course-filter">
            <label htmlFor="course-filter">Show</label>
            <select id="course-filter" value={courseView} onChange={(event) => setCourseView(event.target.value as CourseView)}>
              <option value="current">Current courses ({courses.items.filter(course => course.status === 'current').length})</option>
              <option value="archived">Archived courses ({courses.items.filter(course => course.status === 'archived').length})</option>
              <option value="all">All courses ({courses.items.length})</option>
            </select>
          </div>
        )}
        {courses.status === 'ready' && (courses.items.length === 0 ? (
          <p role="status">This account has no courses.</p>
        ) : visibleCourses(courses.items, courseView).length === 0 ? (
          <>
            <p role="status">{courseView === 'current' ? 'No current courses.' : 'No archived courses.'}</p>
            <button className="secondary" onClick={() => setCourseView('all')}>Show all courses</button>
          </>
        ) : (
          <fieldset>
            <legend className="visually-hidden">Choose a course</legend>
            {visibleCourses(courses.items, courseView).map((course) => (
              <label key={course.courseId} className="course-option">
                <input type="radio" name="course" value={course.courseId} disabled={!course.canAccess}
                  checked={selectedCourse?.courseId === course.courseId} onChange={() => setSelectedCourse(course)} />
                <span>{course.title}{!course.canAccess && <small>Access unavailable</small>}</span>
              </label>
            ))}
          </fieldset>
        ))}
        {desktop.mode === 'brightspace' && courses.status === 'ready' && <button className="secondary" onClick={() => {
          setSelectedCourse(undefined);
          setCourses({ status: 'loading' });
          setAttempt(attempt + 1);
        }}>Refresh courses</button>}
        {desktop.mode === 'brightspace' && (
          <>
            <button className="secondary" disabled={clearingCache} onClick={() => void clearCache()}>
              {clearingCache ? 'Clearing cached materials…' : 'Clear cached materials'}
            </button>
            {cacheStatus && <p role={cacheStatus.error ? 'alert' : 'status'}>{cacheStatus.message}</p>}
          </>
        )}
      </section>
      {selectedCourse ? (
        <QuestionForm key={`${selectedCourse.courseId}:${draft?.id ?? 0}`} desktop={desktop} reconnect={reconnect}
          course={selectedCourse} onLessonReady={lessonReady} draft={draft?.question} />
      ) : (
        <section className="question-panel" aria-labelledby="question-heading">
          <h2 id="question-heading">Ask a study question</h2>
          <p>Choose a course to see its lecture materials and ask a question.</p>
        </section>
      )}
    </div>
    {desktop.mode === 'brightspace' && (
      <LessonLibrary desktop={desktop} refreshKey={lessonsVersion} courseTitle={courseTitle} reconnect={reconnect}
        onRegenerate={regenerate} />
    )}
    </>
  );
}

function QuestionForm({ desktop, reconnect, course, onLessonReady, draft }: WorkspaceProps & {
  course: Course; onLessonReady: () => void; draft?: string;
}) {
  const [documents, setDocuments] = useState<LoadState<CourseDocument>>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [documentId, setDocumentId] = useState('');
  const [question, setQuestion] = useState(draft ?? '');
  const [validation, setValidation] = useState('');
  const [preview, setPreview] = useState<SourcePreview>();
  const [job, setJob] = useState<LessonJob>();
  const [approved, setApproved] = useState(false);
  const [approving, setApproving] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [sending, setSending] = useState(false);
  const [indexedIds, setIndexedIds] = useState<ReadonlySet<string>>(new Set());
  const [indexRefresh, setIndexRefresh] = useState(0);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const active = useRef(false);

  // CA-709: a regenerated prompt arrives ready to edit.
  useEffect(() => {
    if (draft === undefined) return;
    textarea.current?.focus();
    textarea.current?.scrollIntoView({ block: 'center' });
  }, [draft]);
  const visiblePreview = useRef<string | undefined>(undefined);
  const reviewRequest = useRef(0);

  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
      if (visiblePreview.current) void desktop.discardPreview(visiblePreview.current).catch(() => {});
    };
  }, [desktop]);

  useEffect(() => {
    let current = true;
    void desktop.listDocuments(course.courseId).then((result) => {
      if (!current) return;
      if (result.ok) setDocuments({ status: 'ready', items: result.value });
      else if (result.error.code === 'session_expired') reconnect();
      else setDocuments({ status: 'error', message: desktop.mode === 'brightspace' ? result.error.message : undefined });
    }).catch(() => { if (current) setDocuments({ status: 'error' }); });
    return () => { current = false; };
  }, [desktop, course.courseId, attempt, reconnect]);

  const materials = documents.status === 'ready' ? documents.items : [];
  const hasPdf = materials.some((document) => document.supported);
  const selectedDocument = materials.find((document) => document.documentId === documentId && document.supported);
  // A live course-wide search can only find lectures already indexed on this device.
  const needsIndex = desktop.mode === 'brightspace' && !documentId && indexedIds.size === 0;
  const canSubmit = hasPdf && !needsIndex && (!documentId || !!selectedDocument);

  function clearFeedback() {
    ++reviewRequest.current;
    if (visiblePreview.current) void desktop.discardPreview(visiblePreview.current).catch(() => {});
    visiblePreview.current = undefined;
    setFeedback('');
    setPreview(undefined);
    setApproved(false);
    setApproving(false);
    setSending(false);
  }

  function refreshMaterials() {
    setDocumentId('');
    clearFeedback();
    setDocuments({ status: 'loading' });
    setAttempt(attempt + 1);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit || sending) return;
    clearFeedback();
    const submitted = reviewRequest.current;
    const trimmed = question.trim();
    if (!trimmed || trimmed.length > QUESTION_MAX_LENGTH) {
      setValidation(trimmed ? `Use ${QUESTION_MAX_LENGTH} characters or fewer.` : 'Enter a study question.');
      textarea.current?.focus();
      return;
    }

    setValidation('');
    setSending(true);
    try {
      const result = await desktop.requestPreview({
        courseId: course.courseId,
        ...(selectedDocument ? { documentId: selectedDocument.documentId } : {}),
        question: trimmed,
      });
      if (!active.current || submitted !== reviewRequest.current) {
        if (result.ok) void desktop.discardPreview(result.value.previewId).catch(() => {});
        return;
      }
      if (result.ok) {
        visiblePreview.current = result.value.previewId;
        setPreview(result.value);
        if (selectedDocument && desktop.mode === 'brightspace') setIndexRefresh(value => value + 1);
      } else if (result.error.code === 'session_expired') reconnect();
      else if (result.error.code === 'access_denied' || result.error.code === 'document_unavailable') {
        const problem = result.error.code === 'access_denied' ? 'Access to this lecture was denied.' : 'This lecture is no longer available.';
        setFeedback(`${problem} Choose another lecture or course.`);
        if (selectedDocument) {
          setDocumentId('');
          setDocuments({ status: 'ready', items: materials.filter((document) => document.documentId !== selectedDocument.documentId) });
        }
      } else if (desktop.mode === 'fixture' && result.error.code === 'internal_error') {
        setFeedback('Could not submit your question. Try again.');
      } else setFeedback(result.error.message);
    } catch {
      if (active.current && submitted === reviewRequest.current) setFeedback('Could not submit your question. Try again.');
    } finally {
      if (active.current && submitted === reviewRequest.current) setSending(false);
    }
  }

  async function approve(previewId: string) {
    if (approving || approved || visiblePreview.current !== previewId) return;
    setApproving(true);
    setFeedback('');
    try {
      const result = await desktop.approvePreview(previewId);
      if (!active.current || visiblePreview.current !== previewId) return;
      if (result.ok && result.value.previewId === previewId) {
        setApproved(true);
        if (result.value.job) setJob(result.value.job);
      } else if (!result.ok && result.error.code === 'session_expired') reconnect();
      else if (!result.ok && ['preview_refresh_required', 'preview_not_found'].includes(result.error.code)) refreshApproval();
      else setFeedback(result.ok ? 'The approval could not be verified.' : result.error.message);
    } catch {
      if (active.current && visiblePreview.current === previewId) setFeedback('Could not approve the source preview. Try again.');
    } finally {
      if (active.current && visiblePreview.current === previewId) setApproving(false);
    }
  }

  // A retry reuses the job's original approval. When that approval has expired, drop the
  // stale job and keep any newer preview on screen so it can be approved instead.
  function retireExpiredJob() {
    setJob(undefined);
    setFeedback('That lesson\u2019s approval expired. Review sources, then choose Approve and generate lesson to start a new one.');
  }

  function refreshApproval() {
    clearFeedback();
    setFeedback('The passages changed or expired. Review sources again before approving.');
  }

  async function openSource(previewId: string, sourceDocumentId: string) {
    try {
      const result = await desktop.openPreviewSource(previewId, sourceDocumentId);
      if (active.current && visiblePreview.current === previewId && !result.ok) setFeedback(result.error.message);
    } catch {
      if (active.current && visiblePreview.current === previewId) setFeedback('Could not open the source link.');
    }
  }

  return (
    <section className="question-panel" aria-labelledby="question-heading">
      <h2 id="question-heading">Ask a study question</h2>
      <p className="chosen-course">{course.title}</p>
      {documents.status === 'loading' && <p role="status">Loading lecture materials…</p>}
      {documents.status === 'error' && (
        <>
          <p role="alert">{documents.message ?? 'Could not load lecture materials.'}</p>
          <button className="secondary" onClick={refreshMaterials}>Retry materials</button>
        </>
      )}
      {desktop.mode === 'brightspace' && documents.status === 'ready' && <button className="secondary" onClick={refreshMaterials}>Refresh materials</button>}
      {documents.status === 'ready' && (
        <MaterialPicker desktop={desktop} courseId={course.courseId} materials={materials} reconnect={reconnect}
          onIndexedChange={setIndexedIds} refreshKey={indexRefresh} />
      )}
      <form onSubmit={submit} noValidate>
        <label htmlFor="lecture">Lecture <span>(optional)</span></label>
        <select id="lecture" value={documentId} disabled={!hasPdf || sending}
          onChange={(event) => { setDocumentId(event.target.value); clearFeedback(); }}>
          <option value="">Entire course</option>
          {materials.map((document) => (
            <option key={document.documentId} value={document.documentId} disabled={!document.supported}>
              {document.title}{!document.supported ? ' (unsupported format)' : ''}
            </option>
          ))}
        </select>
        {documents.status === 'ready' && !hasPdf && (
          <p role="status">This course has no supported lecture PDFs. Choose another course to ask a question.</p>
        )}
        <label htmlFor="question">Your question</label>
        <textarea id="question" ref={textarea} rows={4} value={question}
          readOnly={sending} aria-invalid={!!validation} aria-describedby={validation ? 'question-error' : undefined}
          onChange={(event) => { setQuestion(event.target.value); setValidation(''); clearFeedback(); }} />
        {validation && <p id="question-error" role="alert">{validation}</p>}
        {hasPdf && needsIndex && (
          <p className="hint" role="status">Download lectures above to search the entire course, or choose one lecture.</p>
        )}
        <button type="submit" disabled={!canSubmit} aria-disabled={sending || undefined}>
          {sending ? 'Reviewing sources…' : desktop.mode === 'fixture' ? 'Submit question' : 'Review sources'}
        </button>
      </form>
      {feedback && <p className="feedback" role="alert">{feedback}</p>}
      <div className="submission" role="status">
        {preview && (
          <>
            <strong>{desktop.mode === 'fixture' ? 'Sample submission received' : 'Sources ready to review'}</strong>
            <p>{preview.question}</p>
            <p className="hint">{course.title} · {selectedDocument?.title ?? 'Entire course'}</p>
          </>
        )}
      </div>
      {preview && (
        <section className="source-preview" aria-labelledby="sources-heading">
          <h3 id="sources-heading">Source passages</h3>
          <ol>
            {preview.excerpts.map((source, index) => (
              <li key={`${source.documentId}:${source.sourceRevision}:${source.page}:${index}`}>
                <p><strong>{source.title}</strong> · PDF page {source.page}</p>
                <blockquote>{source.text}</blockquote>
                {source.hasSourceLink && (
                  <button type="button" className="secondary" onClick={() => void openSource(preview.previewId, source.documentId)}>
                    Open {source.title} in Brightspace
                  </button>
                )}
              </li>
            ))}
          </ol>
          {!approved && <button type="button" aria-disabled={approving || undefined}
            onClick={() => void approve(preview.previewId)}>{approving ? 'Approving…' : desktop.mode === 'fixture' ? 'Approve sample sources' : 'Approve and generate lesson'}</button>}
          {approved && desktop.mode === 'fixture' && <p role="status">Sample sources approved.</p>}
        </section>
      )}
      {job && <LessonJobPanel key={job.jobId} initialJob={job} desktop={desktop} reconnect={reconnect} refreshSources={retireExpiredJob} onCompleted={onLessonReady} />}
    </section>
  );
}

createRoot(document.getElementById('root')!).render(<Desktop desktop={window.desktop} />);
