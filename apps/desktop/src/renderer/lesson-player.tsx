import { useEffect, useState } from 'react';
import { lessonMediaUrl, type LessonLibraryAdapter, type LessonVideo } from '../shared/desktop';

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
    </figure>
  );
}

type Library = { status: 'loading' } | { status: 'ready'; items: LessonVideo[] } | { status: 'error'; message: string };

export function LessonLibrary({ desktop, refreshKey, courseTitle, reconnect }: {
  desktop: LessonLibraryAdapter;
  refreshKey: number;
  courseTitle: (courseId: string) => string | undefined;
  reconnect: () => void;
}) {
  const [library, setLibrary] = useState<Library>({ status: 'loading' });
  const [selected, setSelected] = useState<string>();
  const [confirming, setConfirming] = useState<string>();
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
  const name = (lesson: LessonVideo) => `${courseTitle(lesson.courseId) ?? 'Course lesson'} · ${formatDate(lesson.createdAt)}`;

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
              <button type="button" className="lesson-pick" aria-pressed={lesson.videoId === selected}
                onClick={() => { setSelected(lesson.videoId); setConfirming(undefined); }}>
                <strong>{courseTitle(lesson.courseId) ?? 'Course lesson'}</strong>
                <span className="hint">{formatDate(lesson.createdAt)} · {formatDuration(lesson.durationSeconds)}</span>
              </button>
              {confirming === lesson.videoId ? (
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
