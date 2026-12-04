import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { QUESTION_MAX_LENGTH, type ConnectionState, type Course, type CourseDocument, type CourseQuestion, type CourseWorkspaceAdapter } from '../shared/desktop';

declare global {
  interface Window {
    desktop: CourseWorkspaceAdapter;
  }
}

type LoadState<T> = { status: 'loading' | 'error' } | { status: 'ready'; items: T[] };

interface WorkspaceProps {
  desktop: CourseWorkspaceAdapter;
  reconnect: () => void;
}

function Desktop({ desktop }: { desktop: CourseWorkspaceAdapter }) {
  const [connection, setConnection] = useState<ConnectionState>();
  const [busy, setBusy] = useState(true);
  const [failed, setFailed] = useState(false);
  const connectButton = useRef<HTMLButtonElement>(null);
  const workspaceHeading = useRef<HTMLHeadingElement>(null);
  const moveFocus = useRef(false);

  const changeConnection = useCallback(async (action: () => Promise<ConnectionState>) => {
    setBusy(true);
    setFailed(false);
    try {
      setConnection(await action());
    } catch {
      setConnection(undefined);
      setFailed(true);
    } finally {
      setBusy(false);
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

  function updateConnection(action: () => Promise<ConnectionState>) {
    moveFocus.current = true;
    void changeConnection(action);
  }

  return (
    <>
      <header className="app-header">
        <div className="frame header-content">
          <span className="wordmark">CUNYAnimate</span>
          <div className="connection">
            <span role="status" className="connection-status">
              {busy ? 'Updating connection…' : connected ? 'Sample account connected' : 'Disconnected'}
            </span>
            {connected && <button className="secondary" disabled={busy} onClick={() => updateConnection(desktop.disconnect)}>Disconnect</button>}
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
            {expired && <p role="alert">Your sample session expired. Reconnect to select a course and submit a question.</p>}
            <p>Use a sample Brightspace account to choose a course and try a study question.</p>
            {(failed || connection?.state === 'error') && <p role="alert">The connection could not be loaded. Try connecting again.</p>}
            <button ref={connectButton} disabled={busy} onClick={() => updateConnection(desktop.connect)}>
              {expired ? 'Reconnect sample account' : 'Connect sample account'}
            </button>
          </section>
        )}
      </main>
    </>
  );
}

function ConnectedWorkspace({ desktop, reconnect }: WorkspaceProps) {
  const [courses, setCourses] = useState<LoadState<Course>>({ status: 'loading' });
  const [selectedCourse, setSelectedCourse] = useState<Course>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    void desktop.listCourses().then((result) => {
      if (!current) return;
      if (result.ok) setCourses({ status: 'ready', items: result.value });
      else if (result.error.code === 'session_expired') reconnect();
      else setCourses({ status: 'error' });
    }).catch(() => { if (current) setCourses({ status: 'error' }); });
    return () => { current = false; };
  }, [desktop, attempt, reconnect]);

  return (
    <div className="workspace">
      <section className="courses" aria-labelledby="courses-heading">
        <h2 id="courses-heading">Courses</h2>
        {courses.status === 'loading' && <p role="status">Loading courses…</p>}
        {courses.status === 'error' && (
          <>
            <p role="alert">Could not load your courses.</p>
            <button className="secondary" onClick={() => { setCourses({ status: 'loading' }); setAttempt(attempt + 1); }}>Retry courses</button>
          </>
        )}
        {courses.status === 'ready' && (courses.items.length === 0 ? (
          <p role="status">This account has no courses.</p>
        ) : (
          <fieldset>
            <legend className="visually-hidden">Choose a course</legend>
            {courses.items.map((course) => (
              <label key={course.courseId} className="course-option">
                <input type="radio" name="course" value={course.courseId} disabled={!course.canAccess}
                  checked={selectedCourse?.courseId === course.courseId} onChange={() => setSelectedCourse(course)} />
                <span>{course.title}{!course.canAccess && <small>Access unavailable</small>}</span>
              </label>
            ))}
          </fieldset>
        ))}
      </section>
      {selectedCourse ? (
        <QuestionForm key={selectedCourse.courseId} desktop={desktop} reconnect={reconnect} course={selectedCourse} />
      ) : (
        <section className="question-panel" aria-labelledby="question-heading">
          <h2 id="question-heading">Ask a study question</h2>
          <p>Choose a course to see its lecture materials and ask a question.</p>
        </section>
      )}
    </div>
  );
}

function QuestionForm({ desktop, reconnect, course }: WorkspaceProps & { course: Course }) {
  const [documents, setDocuments] = useState<LoadState<CourseDocument>>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [documentId, setDocumentId] = useState('');
  const [question, setQuestion] = useState('');
  const [validation, setValidation] = useState('');
  const [submission, setSubmission] = useState<CourseQuestion>();
  const [feedback, setFeedback] = useState('');
  const [sending, setSending] = useState(false);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const active = useRef(false);

  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

  useEffect(() => {
    let current = true;
    void desktop.listDocuments(course.courseId).then((result) => {
      if (!current) return;
      if (result.ok) setDocuments({ status: 'ready', items: result.value });
      else if (result.error.code === 'session_expired') reconnect();
      else setDocuments({ status: 'error' });
    }).catch(() => { if (current) setDocuments({ status: 'error' }); });
    return () => { current = false; };
  }, [desktop, course.courseId, attempt, reconnect]);

  const materials = documents.status === 'ready' ? documents.items : [];
  const hasPdf = materials.some((document) => document.supported);
  const selectedDocument = materials.find((document) => document.documentId === documentId && document.supported);
  const canSubmit = hasPdf && (!documentId || !!selectedDocument);

  function clearFeedback() {
    setFeedback('');
    setSubmission(undefined);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit || sending) return;
    clearFeedback();
    const trimmed = question.trim();
    if (!trimmed || trimmed.length > QUESTION_MAX_LENGTH) {
      setValidation(trimmed ? `Use ${QUESTION_MAX_LENGTH} characters or fewer.` : 'Enter a study question.');
      textarea.current?.focus();
      return;
    }

    setValidation('');
    setSending(true);
    try {
      const result = await desktop.submitQuestion({
        courseId: course.courseId,
        ...(selectedDocument ? { documentId: selectedDocument.documentId } : {}),
        question: trimmed,
      });
      if (!active.current) return;
      if (result.ok) setSubmission(result.value);
      else if (result.error.code === 'session_expired') reconnect();
      else if (result.error.code === 'access_denied' || result.error.code === 'document_unavailable') {
        const problem = result.error.code === 'access_denied' ? 'Access to this lecture was denied.' : 'This lecture is no longer available.';
        setFeedback(`${problem} Choose another lecture or course.`);
        if (selectedDocument) {
          setDocumentId('');
          setDocuments({ status: 'ready', items: materials.filter((document) => document.documentId !== selectedDocument.documentId) });
        }
      } else setFeedback('Could not submit your question. Try again.');
    } catch {
      if (active.current) setFeedback('Could not submit your question. Try again.');
    } finally {
      if (active.current) setSending(false);
    }
  }

  return (
    <section className="question-panel" aria-labelledby="question-heading">
      <h2 id="question-heading">Ask a study question</h2>
      <p className="chosen-course">{course.title}</p>
      {documents.status === 'loading' && <p role="status">Loading lecture materials…</p>}
      {documents.status === 'error' && (
        <>
          <p role="alert">Could not load lecture materials.</p>
          <button className="secondary" onClick={() => { setDocuments({ status: 'loading' }); setAttempt(attempt + 1); }}>Retry materials</button>
        </>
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
          readOnly={sending} aria-invalid={!!validation} aria-describedby={validation ? 'question-limit question-error' : 'question-limit'}
          onChange={(event) => { setQuestion(event.target.value); setValidation(''); clearFeedback(); }} />
        <p id="question-limit" className="hint">Use up to {QUESTION_MAX_LENGTH} characters.</p>
        {validation && <p id="question-error" role="alert">{validation}</p>}
        <button type="submit" disabled={!canSubmit} aria-disabled={sending || undefined}>{sending ? 'Submitting…' : 'Submit question'}</button>
      </form>
      {feedback && <p className="feedback" role="alert">{feedback}</p>}
      <div className="submission" role="status">
        {submission && (
          <>
            <strong>Sample submission received</strong>
            <p>{submission.question}</p>
            <p className="hint">{course.title} · {submission.documentId ? selectedDocument?.title : 'Entire course'}</p>
          </>
        )}
      </div>
    </section>
  );
}

createRoot(document.getElementById('root')!).render(<Desktop desktop={window.desktop} />);
