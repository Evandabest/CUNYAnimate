import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { createPortal } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { QUESTION_MAX_LENGTH, type ConnectionState, type Course, type CourseDocument, type DesktopApi, type LessonJob, type LessonVideo, type SourcePreview } from '../shared/desktop';
import { courseDetails, parseCourseName, shortCourseName } from '../shared/course-name';
import { LessonJobPanel } from './lesson-job';
import { MaterialPicker } from './material-picker';
import { LessonLibrary } from './lesson-player';
import { Menu, TabPanel, Tabs } from './menu';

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
  const [materialsAccessDenied, setMaterialsAccessDenied] = useState(false);
  const [headerSlot, setHeaderSlot] = useState<HTMLDivElement | null>(null);
  const connectButton = useRef<HTMLButtonElement>(null);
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
    if (connected) document.querySelector<HTMLElement>('main h1')?.focus();
    else connectButton.current?.focus();
  }, [busy, connected]);

  function updateConnection(action: () => Promise<ConnectionState>, kind: PendingConnection) {
    moveFocus.current = true;
    void changeConnection(action, kind);
  }

  const status = pending === 'sign-in' ? 'Waiting for sign-in…'
    : busy ? 'Updating connection…'
    : !connected ? 'Not signed in'
    : materialsAccessDenied ? 'Materials access denied'
    : fixture ? 'Sample account connected' : 'Brightspace connected';
  const statusClass = !busy && connected ? (materialsAccessDenied ? 'is-warning' : 'is-connected') : '';

  return (
    <>
      <header className="app-header">
        <div className="frame header-content">
          <span className="wordmark">CUNYAnimate</span>
          <div className="header-slot" ref={setHeaderSlot} />
          <div className="connection">
            <span role="status" className={`connection-status ${statusClass}`}>{status}</span>
            {connected && (
              <Menu label="Account" className="account-menu">
                {!fixture && <button type="button" disabled={busy} onClick={() => updateConnection(desktop.connect, 'sign-in')}>Sign in again</button>}
                <button type="button" disabled={busy} onClick={() => updateConnection(desktop.disconnect, 'sign-out')}>Disconnect</button>
              </Menu>
            )}
          </div>
        </div>
      </header>
      <main className="frame">
        {connected ? (
          <ConnectedWorkspace key={connection.account_id} desktop={desktop} reconnect={reconnect} headerSlot={headerSlot}
            onMaterialsAccessDenied={setMaterialsAccessDenied} />
        ) : (
          <section className="connection-panel" aria-labelledby="connect-heading">
            <h1 id="connect-heading" tabIndex={-1}>
              {expired ? 'Session expired' : fixture ? 'Try CUNYAnimate' : 'Connect your CUNY account'}
            </h1>
            {expired ? (
              <p className="notice is-error" role="alert">{fixture ? 'Reconnect to return to the sample course.' : 'Sign in again to return to your courses.'}</p>
            ) : (
              <p className="lede">{fixture ? 'Explore a sample course and try a study question.'
                : pending === 'sign-in' ? 'Complete sign-in and MFA in the Brightspace window.'
                : 'Brightspace opens in a separate window for sign-in and MFA. Then you can browse your courses and start a lesson.'}</p>
            )}
            {!expired && connection?.error && <p className="notice is-error" role="alert">{connection.error.message}</p>}
            {failed && <p className="notice is-error" role="alert">The connection could not be loaded. Try connecting again.</p>}
            <div className="form-actions">
              <button ref={connectButton} disabled={busy} onClick={() => updateConnection(desktop.connect, 'sign-in')}>
                {fixture ? (expired ? 'Reconnect sample account' : 'Connect sample account') : (expired ? 'Sign in again' : 'Sign in to Brightspace')}
              </button>
              {!fixture && pending === 'sign-in' && <button className="secondary" onClick={() => updateConnection(desktop.disconnect, 'sign-out')}>Cancel sign-in</button>}
            </div>
          </section>
        )}
      </main>
    </>
  );
}

type CourseView = 'current' | 'archived' | 'all';
type CourseTab = 'ask' | 'lessons' | 'materials';

function visibleCourses(items: Course[], view: CourseView) {
  const shown = view === 'all' ? items : items.filter(course => course.status === view);
  // Classes (with a course code) first, by code; other Brightspace spaces (trainings, resources) after.
  const key = (course: Course) => parseCourseName(course.title).code ?? '\uffff';
  return [...shown].sort((a, b) => key(a).localeCompare(key(b), undefined, { numeric: true }));
}

function plural(count: number, word: string) {
  return `${count} ${word}${count === 1 ? '' : 's'}`;
}

function ConnectedWorkspace({ desktop, reconnect, headerSlot, onMaterialsAccessDenied }: WorkspaceProps & {
  headerSlot: HTMLElement | null;
  onMaterialsAccessDenied: (denied: boolean) => void;
}) {
  const [courses, setCourses] = useState<LoadState<Course>>({ status: 'loading' });
  const [courseId, setCourseId] = useState<string>();
  const [attempt, setAttempt] = useState(0);
  const [clearingCache, setClearingCache] = useState(false);
  const [notice, setNotice] = useState<{ message: string; error?: true }>();
  const [lessonsVersion, setLessonsVersion] = useState(0);
  const [lessons, setLessons] = useState<LessonVideo[]>([]);
  const [draft, setDraft] = useState<{ id: number; question: string }>();
  const [courseView, setCourseView] = useState<CourseView>(() => {
    const saved = sessionStorage.getItem('course-view');
    return saved === 'archived' || saved === 'all' ? saved : 'current';
  });
  useEffect(() => { sessionStorage.setItem('course-view', courseView); }, [courseView]);
  const live = desktop.mode === 'brightspace';
  const lessonReady = useCallback(() => setLessonsVersion(value => value + 1), []);
  const courseTitle = useCallback((id: string) =>
    courses.status === 'ready' ? courses.items.find(course => course.courseId === id)?.title : undefined, [courses]);
  const course = courses.status === 'ready' ? courses.items.find(item => item.courseId === courseId) : undefined;

  useEffect(() => {
    let current = true;
    void desktop.listCourses().then((result) => {
      if (!current) return;
      if (result.ok) setCourses({ status: 'ready', items: result.value });
      else if (result.error.code === 'session_expired') reconnect();
      else setCourses({ status: 'error', message: live ? result.error.message : undefined });
    }).catch(() => { if (current) setCourses({ status: 'error' }); });
    return () => { current = false; };
  }, [desktop, attempt, reconnect, live]);

  // Lesson counts for the course list and tabs (the Lessons tab keeps its own list in step).
  useEffect(() => {
    if (!live) return;
    let current = true;
    void desktop.listLessons().then(result => { if (current && result.ok) setLessons(result.value); }).catch(() => {});
    return () => { current = false; };
  }, [desktop, lessonsVersion, live]);

  function openCourse(id: string | undefined) {
    setCourseId(id);
    setDraft(undefined);
    setNotice(undefined);
    if (!id) requestAnimationFrame(() => document.querySelector<HTMLElement>('main h1')?.focus());
  }

  async function clearCache() {
    setClearingCache(true);
    setNotice(undefined);
    try {
      const result = await desktop.clearCachedMaterials();
      if (result.ok) {
        setCourseId(undefined);
        setAttempt(value => value + 1);
        setNotice({ message: 'Cached course materials cleared.' });
      } else if (result.error.code === 'session_expired') reconnect();
      else setNotice({ message: result.error.message, error: true });
    } catch {
      setNotice({ message: 'Could not clear cached course materials. Try again.', error: true });
    } finally {
      setClearingCache(false);
    }
  }

  const ready = courses.status === 'ready' ? courses.items : [];
  const counts = (id: string) => lessons.filter(lesson => lesson.courseId === id).length;
  const group = (status: Course['status']) => ready.filter(item => item.status === status && item.canAccess);
  const switcher = ready.length > 0 && headerSlot && createPortal(
    <div className="course-switcher select-control">
      <label htmlFor="course-switcher" className="visually-hidden">Course</label>
      <select id="course-switcher" value={courseId ?? ''} onChange={event => openCourse(event.target.value || undefined)}>
        <option value="">All courses</option>
        {(['current', 'archived'] as const).map(status => group(status).length > 0 && (
          <optgroup key={status} label={status === 'current' ? 'Current' : 'Archived'}>
            {group(status).map(item => <option key={item.courseId} value={item.courseId}>{shortCourseName(item.title)}</option>)}
          </optgroup>
        ))}
      </select>
    </div>, headerSlot);

  return (
    <>
      {switcher}
      {notice && <p className={`notice ${notice.error ? 'is-error' : ''}`} role={notice.error ? 'alert' : 'status'}>{notice.message}</p>}
      {course ? (
        <CourseView key={course.courseId} desktop={desktop} reconnect={reconnect} course={course}
          onMaterialsAccessDenied={onMaterialsAccessDenied}
          lessonsVersion={lessonsVersion} onLessonReady={lessonReady} lessonCount={counts(course.courseId)}
          onLessons={setLessons} draft={draft} courseTitle={courseTitle}
          onRegenerate={lesson => setDraft(previous => ({ id: (previous?.id ?? 0) + 1, question: lesson.question }))}
          onBack={() => openCourse(undefined)} />
      ) : (
        <section className="courses" aria-labelledby="courses-heading">
          <div className="page-head">
            <h1 id="courses-heading" tabIndex={-1}>Your courses</h1>
            {courses.status === 'ready' && ready.length > 0 && (
              <div className="course-toolbar">
                <div className="course-filter">
                  <label htmlFor="course-filter">Course status</label>
                  <div className="select-control">
                    <select id="course-filter" name="course-status" value={courseView} onChange={(event) => setCourseView(event.target.value as CourseView)}>
                      <option value="current">Current courses ({ready.filter(item => item.status === 'current').length})</option>
                      <option value="archived">Archived courses ({ready.filter(item => item.status === 'archived').length})</option>
                      <option value="all">All courses ({ready.length})</option>
                    </select>
                  </div>
                </div>
                {live && (
                  <Menu label="Manage" className="manage-menu">
                    <button type="button" onClick={() => { setCourseId(undefined); setCourses({ status: 'loading' }); setAttempt(attempt + 1); }}>Refresh courses</button>
                    <button type="button" disabled={clearingCache} onClick={() => void clearCache()}>
                      {clearingCache ? 'Clearing cached materials…' : 'Clear cached materials'}
                    </button>
                  </Menu>
                )}
              </div>
            )}
          </div>
          {courses.status === 'loading' && <p role="status">Loading courses…</p>}
          {courses.status === 'error' && (
            <div className="inline-alert">
              <p role="alert">{courses.message ?? 'Could not load your courses.'}</p>
              <button className="secondary" onClick={() => { setCourses({ status: 'loading' }); setAttempt(attempt + 1); }}>Retry courses</button>
            </div>
          )}
          {courses.status === 'ready' && (ready.length === 0 ? (
            <p role="status">This account has no courses.</p>
          ) : visibleCourses(ready, courseView).length === 0 ? (
            <div className="empty">
              <p role="status">{courseView === 'current' ? 'No current courses.' : 'No archived courses.'}</p>
              <button className="secondary" onClick={() => setCourseView('all')}>Show all courses</button>
            </div>
          ) : (
            <ul className="course-list" aria-label={courseView === 'current' ? 'Current courses' : courseView === 'archived' ? 'Archived courses' : 'All courses'}>
              {visibleCourses(ready, courseView).map((item) => {
                const parsed = parseCourseName(item.title);
                const count = counts(item.courseId);
                return (
                  <li key={item.courseId}>
                    <button type="button" className="course-row" data-course-id={item.courseId} disabled={!item.canAccess}
                      onClick={() => openCourse(item.courseId)}>
                      <span className="course-code">{parsed.code ?? ''}</span>
                      <span className="course-title">{parsed.name}</span>
                      <span className="course-details">{courseDetails(parsed)}{!item.canAccess && ' · Access unavailable'}</span>
                      {live && <span className="course-count">{count ? plural(count, 'lesson') : ''}</span>}
                    </button>
                  </li>
                );
              })}
            </ul>
          ))}
        </section>
      )}
    </>
  );
}

function CourseView({ desktop, reconnect, course, lessonsVersion, onLessonReady, lessonCount, onLessons, draft, courseTitle, onRegenerate, onBack, onMaterialsAccessDenied }: WorkspaceProps & {
  course: Course;
  lessonsVersion: number;
  onLessonReady: () => void;
  lessonCount: number;
  onLessons: (lessons: LessonVideo[]) => void;
  draft?: { id: number; question: string };
  courseTitle: (courseId: string) => string | undefined;
  onRegenerate: (lesson: LessonVideo) => void;
  onBack: () => void;
  onMaterialsAccessDenied: (denied: boolean) => void;
}) {
  const [tab, setTab] = useState<CourseTab>('ask');
  const [documents, setDocuments] = useState<LoadState<CourseDocument>>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [indexedIds, setIndexedIds] = useState<ReadonlySet<string>>(new Set());
  const [indexRefresh, setIndexRefresh] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const parsed = parseCourseName(course.title);
  const live = desktop.mode === 'brightspace';

  useEffect(() => { heading.current?.focus(); }, []);
  useEffect(() => () => onMaterialsAccessDenied(false), [onMaterialsAccessDenied]);

  function regenerateLesson(lesson: LessonVideo) {
    setTab('ask');
    onRegenerate(lesson);
  }

  useEffect(() => {
    let current = true;
    void desktop.listDocuments(course.courseId).then((result) => {
      if (!current) return;
      if (result.ok) {
        setDocuments({ status: 'ready', items: result.value });
        onMaterialsAccessDenied(false);
      } else if (result.error.code === 'session_expired') {
        reconnect();
      } else {
        if (result.error.code === 'access_denied') onMaterialsAccessDenied(true);
        setDocuments({ status: 'error', message: live ? result.error.message : undefined });
      }
    }).catch(() => { if (current) setDocuments({ status: 'error' }); });
    return () => { current = false; };
  }, [desktop, course.courseId, attempt, reconnect, live, onMaterialsAccessDenied]);

  function refreshMaterials() {
    setDocuments({ status: 'loading' });
    setAttempt(value => value + 1);
  }

  const materials = documents.status === 'ready' ? documents.items : [];
  const pdfCount = materials.filter(item => item.supported).length;
  const tabs: { id: CourseTab; label: string }[] = [
    { id: 'ask', label: 'Ask' },
    { id: 'lessons', label: lessonCount ? `Lessons (${lessonCount})` : 'Lessons' },
    { id: 'materials', label: documents.status === 'ready' ? `Materials (${pdfCount})` : 'Materials' },
  ];
  const prefix = 'course';

  return (
    <article className="course-view" aria-labelledby="course-heading">
      <nav aria-label="Breadcrumb" className="breadcrumb">
        <button type="button" className="link-button" onClick={onBack}>All courses</button>
        <span aria-hidden="true">/</span>
        <span>{parsed.code ?? 'Course'}</span>
      </nav>
      <header className="masthead">
        {(parsed.code || courseDetails(parsed)) && (
          <p className="masthead-meta">{[parsed.code, courseDetails(parsed)].filter(Boolean).join(' · ')}</p>
        )}
        <h1 id="course-heading" ref={heading} tabIndex={-1}>{parsed.name}</h1>
      </header>
      <Tabs label="Course sections" idPrefix={prefix} tabs={tabs} active={tab} onChange={setTab} />
      <TabPanel idPrefix={prefix} id="ask" active={tab === 'ask'}>
        <QuestionForm key={draft?.id ?? 0} desktop={desktop} reconnect={reconnect} course={course}
          onLessonReady={onLessonReady} onRegenerate={regenerateLesson} draft={draft?.question} documents={documents} materialsVersion={attempt}
          retryMaterials={refreshMaterials} indexedIds={indexedIds}
          openMaterials={() => setTab('materials')} openLessons={() => setTab('lessons')}
          onLectureIndexed={() => setIndexRefresh(value => value + 1)} />
      </TabPanel>
      <TabPanel idPrefix={prefix} id="lessons" active={tab === 'lessons'}>
        {live ? (
          <LessonLibrary desktop={desktop} refreshKey={lessonsVersion} courseTitle={courseTitle} reconnect={reconnect}
            courseId={course.courseId} onItems={onLessons} onRegenerate={regenerateLesson} onAsk={() => {
              setTab('ask');
              requestAnimationFrame(() => heading.current?.closest('.course-view')?.querySelector<HTMLTextAreaElement>('#question')?.focus());
            }} />
        ) : (
          <section className="panel"><h2>Lessons</h2><p>Lessons you make for this course appear here.</p></section>
        )}
      </TabPanel>
      <TabPanel idPrefix={prefix} id="materials" active={tab === 'materials'}>
        <section className="panel" aria-labelledby="course-materials-heading">
          <div className="panel-head">
            <h2 id="course-materials-heading">Lecture materials</h2>
            {live && documents.status !== 'loading' && <button className="secondary" onClick={refreshMaterials}>Refresh materials</button>}
          </div>
          {documents.status === 'loading' && <p role="status">Loading lecture materials…</p>}
          {documents.status === 'error' && <p role="alert">{documents.message ?? 'Could not load lecture materials.'}</p>}
          {documents.status === 'ready' && (
            <MaterialPicker desktop={desktop} courseId={course.courseId} materials={materials} reconnect={reconnect}
              onIndexedChange={setIndexedIds} refreshKey={attempt + indexRefresh} />
          )}
        </section>
      </TabPanel>
    </article>
  );
}

function QuestionForm({ desktop, reconnect, course, onLessonReady, onRegenerate, draft, documents, materialsVersion, retryMaterials, indexedIds, openMaterials, openLessons, onLectureIndexed }: WorkspaceProps & {
  course: Course; onLessonReady: () => void; onRegenerate: (lesson: LessonVideo) => void; draft?: string;
  documents: LoadState<CourseDocument>; materialsVersion: number; retryMaterials: () => void;
  indexedIds: ReadonlySet<string>; openMaterials: () => void; openLessons: () => void; onLectureIndexed: () => void;
}) {
  const [documentId, setDocumentId] = useState('');
  const [question, setQuestion] = useState(draft ?? '');
  const [validation, setValidation] = useState('');
  const [preview, setPreview] = useState<SourcePreview>();
  const [job, setJob] = useState<LessonJob>();
  const [approved, setApproved] = useState(false);
  const [approving, setApproving] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [sending, setSending] = useState(false);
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

  // Refreshing the course's materials starts the question over with the new list.
  const firstMaterials = useRef(materialsVersion);
  // Lectures Brightspace refused or removed stay out of the list until the materials refresh.
  const [gone, setGone] = useState<ReadonlySet<string>>(new Set());
  useEffect(() => {
    if (materialsVersion === firstMaterials.current) return;
    setDocumentId('');
    setGone(new Set());
    clearFeedback();
  }, [materialsVersion]); // eslint-disable-line react-hooks/exhaustive-deps

  const materials = documents.status === 'ready' ? documents.items.filter(item => !gone.has(item.documentId)) : [];
  const lectures = materials.filter((document) => document.supported);
  const unsupportedMaterials = materials.filter((document) => !document.supported);
  const hasPdf = lectures.length > 0;
  const selectedDocument = lectures.find((document) => document.documentId === documentId);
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
        if (selectedDocument && desktop.mode === 'brightspace') onLectureIndexed();
      } else if (result.error.code === 'session_expired') reconnect();
      else if (result.error.code === 'access_denied' || result.error.code === 'document_unavailable') {
        const problem = result.error.code === 'access_denied' ? 'Access to this lecture was denied.' : 'This lecture is no longer available.';
        setFeedback(`${problem} Choose another lecture or course.`);
        if (selectedDocument) {
          setDocumentId('');
          setGone(current => new Set([...current, selectedDocument.documentId]));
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
      <p className="lede">Review the matching lecture passages before generating a lesson.</p>
      {documents.status === 'loading' && <p role="status">Loading lecture materials…</p>}
      {documents.status === 'error' && (
        <div className="inline-alert">
          <p role="alert">{documents.message ?? 'Could not load lecture materials.'}</p>
          <button className="secondary" onClick={retryMaterials}>Retry materials</button>
        </div>
      )}
      <form onSubmit={submit} noValidate className="ask-form">
        <label htmlFor="question">Your question</label>
        <textarea id="question" name="question" ref={textarea} rows={4} value={question}
          placeholder="For example, can you walk me through how this method works?"
          readOnly={sending} aria-invalid={!!validation} aria-describedby={validation ? 'question-error' : undefined}
          onChange={(event) => { setQuestion(event.target.value); setValidation(''); clearFeedback(); }} />
        {validation && <p id="question-error" role="alert">{validation}</p>}
        <div className="ask-source-row">
          <div className="ask-source-field">
            <label htmlFor="lecture">Search sources in</label>
            <div className="select-control">
              <select id="lecture" name="lecture" value={documentId} disabled={!hasPdf || sending}
                onChange={(event) => { setDocumentId(event.target.value); clearFeedback(); }}>
                <option value="">Entire course{desktop.mode === 'brightspace' ? ` · ${indexedIds.size} downloaded ${indexedIds.size === 1 ? 'lecture' : 'lectures'}` : ''}</option>
                {hasPdf && (
                  <optgroup label="Lecture PDFs">
                    {lectures.map(document => <option key={document.documentId} value={document.documentId}>{document.title}</option>)}
                  </optgroup>
                )}
                {unsupportedMaterials.length > 0 && (
                  <optgroup label="Unsupported materials">
                    {unsupportedMaterials.map(document => <option key={document.documentId} value={document.documentId} disabled>{document.title}</option>)}
                  </optgroup>
                )}
              </select>
            </div>
          </div>
          <button type="submit" disabled={!canSubmit} aria-disabled={sending || undefined}>
            {sending ? 'Reviewing sources…' : desktop.mode === 'fixture' ? 'Submit question' : 'Review sources'}
          </button>
        </div>
        {documents.status === 'ready' && !hasPdf && (
          <p role="status">This course has no supported lecture PDFs. Choose another course to ask a question.</p>
        )}
        {hasPdf && needsIndex && (
          <p className="hint" role="status">
            Choose one lecture, or <button type="button" className="link-button" onClick={openMaterials}>download lectures in Materials</button> to search the entire course.
          </p>
        )}
      </form>
      {feedback && <p className="feedback" role="alert">{feedback}</p>}
      <div className="submission" role="status">
        {preview && (
          <>
            <strong>{desktop.mode === 'fixture' ? 'Sample submission received' : 'Sources ready to review'}</strong>
            <p>{preview.question}</p>
            <p className="hint">{selectedDocument?.title ?? 'Entire course'}</p>
          </>
        )}
      </div>
      {preview && (
        <section key={preview.previewId} className="source-preview" aria-labelledby="sources-heading">
          <h3 id="sources-heading">Source passages</h3>
          <ol>
            {preview.excerpts.map((source, index) => (
              <li key={`${source.documentId}:${source.sourceRevision}:${source.page}:${index}`}>
                <details open={index === 0}>
                  <summary>
                    <strong>{source.title}</strong>
                    <span className="hint">PDF page {source.page}</span>
                  </summary>
                  <blockquote>{source.text}</blockquote>
                  {source.hasSourceLink && (
                    <button type="button" className="link-button" aria-label={`Open ${source.title} in Brightspace`}
                      onClick={() => void openSource(preview.previewId, source.documentId)}>
                      Open in Brightspace
                    </button>
                  )}
                </details>
              </li>
            ))}
          </ol>
          {!approved && <button type="button" aria-disabled={approving || undefined}
            onClick={() => void approve(preview.previewId)}>{approving ? 'Approving…' : desktop.mode === 'fixture' ? 'Approve sample sources' : 'Approve and generate lesson'}</button>}
          {approved && desktop.mode === 'fixture' && <p role="status">Sample sources approved.</p>}
        </section>
      )}
      {job && <LessonJobPanel key={job.jobId} initialJob={job} desktop={desktop} reconnect={reconnect}
        refreshSources={retireExpiredJob} onCompleted={onLessonReady} onRegenerate={onRegenerate} />}
      {job && desktop.mode === 'brightspace' && (
        <p className="hint">Lessons are saved in this course’s <button type="button" className="link-button" onClick={openLessons}>Lessons</button> tab.</p>
      )}
    </section>
  );
}

createRoot(document.getElementById('root')!).render(<Desktop desktop={window.desktop} />);
