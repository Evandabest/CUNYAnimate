import { useEffect, useState, type FormEvent } from 'react';
import { LESSON_TITLE_MAX_LENGTH, lessonMediaUrl, type LessonLibraryAdapter, type LessonVideo } from '../shared/desktop';

export function formatDuration(seconds: number) {
  const whole = Math.max(0, Math.round(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}

function formatDate(iso: string) {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

/** Plays one lesson from the app origin; main streams it from the local service with captions. */
export function LessonPlayer({ lesson, label }: { lesson: LessonVideo; label: string }) {
  return (
    <figure className="lesson-player">
      <video key={lesson.videoId} controls preload="metadata" aria-label={label} src={lessonMediaUrl(lesson.videoId, 'video')}>
        <track kind="captions" srcLang="en" label="English" default src={lessonMediaUrl(lesson.videoId, 'captions')} />
      </video>
      <figcaption className="hint">
        {formatDuration(lesson.durationSeconds)} · {lesson.sourcePages} source {lesson.sourcePages === 1 ? 'page' : 'pages'} · Captions on
      </figcaption>
      {lesson.question && (
        <details className="lesson-prompt">
          <summary>Prompt</summary>
          <p>{lesson.question}</p>
        </details>
      )}
    </figure>
  );
}

type Library = { status: 'loading' } | { status: 'ready'; items: LessonVideo[] } | { status: 'error'; message: string };

/** CA-708: inline rename. Saves trimmed text; Escape or Cancel keeps the old title. */
export function RenameLesson({ lesson, rename, done }: {
  lesson: LessonVideo;
  rename: LessonLibraryAdapter['renameLesson'];
  done: (updated?: LessonVideo, message?: string) => void;
}) {
  const [title, setTitle] = useState(lesson.title);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  async function save(event: FormEvent) {
    event.preventDefault();
    const next = title.trim();
    if (!next || next.length > LESSON_TITLE_MAX_LENGTH) {
      setError(`Use a title of 1 to ${LESSON_TITLE_MAX_LENGTH} characters.`);
      return;
    }
    setSaving(true);
    const result = await rename(lesson.videoId, next).catch(() => undefined);
    setSaving(false);
    if (result?.ok) done(result.value, 'Lesson renamed.');
    else setError(result?.error.message ?? 'Could not rename the lesson.');
  }
  return (
    <form className="rename-lesson" onSubmit={save} onKeyDown={(event) => { if (event.key === 'Escape') done(); }}>
      <label htmlFor={`rename-${lesson.videoId}`} className="visually-hidden">Lesson title</label>
      <input id={`rename-${lesson.videoId}`} value={title} maxLength={LESSON_TITLE_MAX_LENGTH} autoFocus
        aria-invalid={!!error} aria-describedby={error ? `rename-error-${lesson.videoId}` : undefined}
        onChange={(event) => { setTitle(event.target.value); setError(''); }} />
      <button type="submit" disabled={saving}>{saving ? 'Saving…' : 'Save title'}</button>
      <button type="button" className="secondary" onClick={() => done()}>Cancel</button>
      {error && <p id={`rename-error-${lesson.videoId}`} role="alert">{error}</p>}
    </form>
  );
}

export function LessonLibrary({ desktop, refreshKey, courseTitle, reconnect, onRegenerate }: {
  desktop: LessonLibraryAdapter;
  refreshKey: number;
  courseTitle: (courseId: string) => string | undefined;
  reconnect: () => void;
  onRegenerate?: (lesson: LessonVideo) => void;
}) {
  const [library, setLibrary] = useState<Library>({ status: 'loading' });
  const [selected, setSelected] = useState<string>();
  const [confirming, setConfirming] = useState<string>();
  const [renaming, setRenaming] = useState<string>();
  const [feedback, setFeedback] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let current = true;
    void desktop.listLessons().then((result) => {
      if (!current) return;
      if (result.ok) {
        setLibrary({ status: 'ready', items: result.value });
        setSelected(id => result.value.some(item => item.videoId === id) ? id : result.value[0]?.videoId);
      } else if (result.error.code === 'session_expired') reconnect();
      else setLibrary({ status: 'error', message: result.error.message });
    }).catch(() => { if (current) setLibrary({ status: 'error', message: 'Your lessons could not be loaded.' }); });
    return () => { current = false; };
  }, [desktop, refreshKey, attempt, reconnect]);

  async function remove(videoId: string) {
    setConfirming(undefined);
    setFeedback('');
    const result = await desktop.deleteLesson(videoId).catch(() => undefined);
    if (result && !result.ok && result.error.code !== 'video_not_found') {
      setFeedback(result.error.message);
      return;
    }
    setFeedback('Lesson removed.');
    setAttempt(value => value + 1);
  }

  const items = library.status === 'ready' ? library.items : [];
  const current = items.find(item => item.videoId === selected);
  const name = (lesson: LessonVideo) => lesson.title;
  function renamed(updated?: LessonVideo, message?: string) {
    setRenaming(undefined);
    if (!updated) return;
    setLibrary(state => state.status === 'ready'
      ? { status: 'ready', items: state.items.map(item => item.videoId === updated.videoId ? updated : item) } : state);
    if (message) setFeedback(message);
  }

  return (
    <section className="lesson-library" aria-labelledby="lessons-heading">
      <div className="lesson-library-header">
        <h2 id="lessons-heading">My lessons</h2>
        <button type="button" className="secondary" onClick={() => setAttempt(value => value + 1)}>Refresh</button>
      </div>
      {library.status === 'loading' && <p role="status">Loading your lessons…</p>}
      {library.status === 'error' && <p role="alert">{library.message}</p>}
      {library.status === 'ready' && items.length === 0 && (
        <p role="status">No lessons yet. Ask a question, review the sources and approve them to make one.</p>
      )}
      {current && <LessonPlayer lesson={current} label={name(current)} />}
      {items.length > 0 && (
        <ul className="lesson-list">
          {items.map(lesson => (
            <li key={lesson.videoId} className={lesson.videoId === selected ? 'selected' : undefined}>
              {renaming === lesson.videoId ? (
                <RenameLesson lesson={lesson} rename={desktop.renameLesson} done={renamed} />
              ) : (
                <button type="button" className="lesson-pick" aria-pressed={lesson.videoId === selected}
                  onClick={() => { setSelected(lesson.videoId); setConfirming(undefined); }}>
                  <strong>{lesson.title}</strong>
                  <span className="hint">{courseTitle(lesson.courseId) ?? 'Course lesson'} · {formatDate(lesson.createdAt)} · {formatDuration(lesson.durationSeconds)}</span>
                </button>
              )}
              {renaming !== lesson.videoId && onRegenerate && lesson.question && (
                <button type="button" className="secondary" aria-label={`Regenerate ${lesson.title}`}
                  onClick={() => onRegenerate(lesson)}>Regenerate</button>
              )}
              {renaming !== lesson.videoId && (
                <button type="button" className="secondary" aria-label={`Rename ${lesson.title}`}
                  onClick={() => { setRenaming(lesson.videoId); setConfirming(undefined); setFeedback(''); }}>Rename</button>
              )}
              {renaming === lesson.videoId ? null : confirming === lesson.videoId ? (
                <span className="lesson-confirm">
                  <button type="button" className="danger" onClick={() => void remove(lesson.videoId)}>Remove lesson</button>
                  <button type="button" className="secondary" onClick={() => setConfirming(undefined)}>Keep</button>
                </span>
              ) : (
                <button type="button" className="secondary" aria-label={`Remove ${name(lesson)}`}
                  onClick={() => setConfirming(lesson.videoId)}>Remove</button>
              )}
            </li>
          ))}
        </ul>
      )}
      {feedback && <p role="status">{feedback}</p>}
    </section>
  );
}
