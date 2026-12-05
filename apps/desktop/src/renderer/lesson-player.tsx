import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { PdfFrame } from './pdf-frame';
import { StudyPanel } from './study-panel';
import { LESSON_TITLE_MAX_LENGTH, lessonMediaUrl, type CourseWorkspaceAdapter, type LessonDetail, type LessonLibraryAdapter, type LessonScene, type LessonVideo } from '../shared/desktop';

export function formatDuration(seconds: number) {
  const whole = Math.max(0, Math.round(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}

function formatDate(iso: string) {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

export type PlayerApi = Pick<LessonLibraryAdapter, 'getLesson' | 'openLessonSource' | 'readLecturePdf' | 'getStudy' | 'writeStudy' | 'copyText' | 'readNotesPdf'> & Pick<CourseWorkspaceAdapter, 'listDocuments'>;

/** CA-711: a lecture PDF in Chromium's viewer, opened at the cited page. */
export function PdfPane({ courseId, documentId, page, title, read, onClose, onOpenBrightspace }: {
  courseId: string; documentId: string; page: number; title: string;
  read: PlayerApi['readLecturePdf'];
  onClose: () => void; onOpenBrightspace?: () => void;
}) {
  const headingId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, [documentId, page]);
  const load = useCallback(() => read(courseId, documentId), [read, courseId, documentId]);
  return (
    <section className="pdf-pane" aria-labelledby={headingId}>
      <div className="pdf-pane-bar">
        <h3 id={headingId} ref={heading} tabIndex={-1}>{title} · Page {page}</h3>
        {onOpenBrightspace && <button type="button" className="secondary" onClick={onOpenBrightspace}>Open in Brightspace</button>}
        <button type="button" className="secondary" onClick={onClose}>Close PDF</button>
      </div>
      <PdfFrame load={load} page={page} title={title} />
    </section>
  );
}

/** The scene playing at time t: the last scene that has started. */
export function sceneAt(scenes: LessonScene[], t: number) {
  let current = -1;
  scenes.forEach((scene, index) => { if (t + 0.05 >= scene.startSeconds) current = index; });
  return current;
}

/** Plays one lesson from the app origin; main streams it from the local service with captions. */
export function LessonPlayer({ lesson, label, desktop, refreshKey = 0, onRegenerate }: {
  lesson: LessonVideo; label: string; desktop?: PlayerApi; refreshKey?: number;
  onRegenerate?: (lesson: LessonVideo) => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const promptId = useId();
  const [promptOpen, setPromptOpen] = useState(false);
  const [detail, setDetail] = useState<LessonDetail>();
  const [titles, setTitles] = useState<Map<string, string>>(new Map());
  const [current, setCurrent] = useState(-1);
  const [feedback, setFeedback] = useState('');
  const [pdf, setPdf] = useState<{ documentId: string; page: number; hasLink: boolean }>();

  useEffect(() => {
    setPdf(undefined);
    if (!desktop) return;
    let live = true;
    setDetail(undefined);
    void desktop.getLesson(lesson.videoId).then(result => { if (live && result.ok) setDetail(result.value); }).catch(() => {});
    void desktop.listDocuments(lesson.courseId).then(result => {
      if (live && result.ok) setTitles(new Map(result.value.map(item => [item.documentId, item.title])));
    }).catch(() => {});
    return () => { live = false; };
  }, [desktop, lesson.videoId, lesson.courseId, refreshKey]);

  const scenes = detail?.scenes ?? [];
  const sync = () => setCurrent(sceneAt(scenes, video.current?.currentTime ?? 0));

  function seek(scene: LessonScene) {
    if (!video.current) return;
    video.current.currentTime = scene.startSeconds;
    void video.current.play().catch(() => {});
  }

  async function openSource(documentId: string) {
    if (!desktop) return;
    setFeedback('');
    const result = await desktop.openLessonSource(lesson.videoId, documentId).catch(() => undefined);
    if (!result?.ok) setFeedback(result?.error.message ?? 'Could not open the source.');
  }

  const sourceName = (documentId: string) => titles.get(documentId) ?? 'Lecture PDF';

  return (
    <div className="lesson-view">
      <div className="lesson-player">
        <figure>
          <video ref={video} key={lesson.videoId} controls preload="metadata" aria-label={label}
            src={lessonMediaUrl(lesson.videoId, 'video')} onTimeUpdate={sync} onSeeked={sync}>
            <track kind="captions" srcLang="en" label="English" default src={lessonMediaUrl(lesson.videoId, 'captions')} />
          </video>
          <figcaption className="hint">
            {formatDuration(lesson.durationSeconds)} · {lesson.sourcePages} source {lesson.sourcePages === 1 ? 'page' : 'pages'} · Captions on
          </figcaption>
        </figure>
        {lesson.question && (
          <div className="lesson-actions">
            <button type="button" className="secondary prompt-button" aria-controls={promptId}
              aria-expanded={promptOpen} onClick={() => setPromptOpen(open => !open)}>
              <span className="chevron" aria-hidden="true" />
              Prompt
            </button>
            {onRegenerate && (
              <button type="button" className="secondary" aria-label={`Regenerate ${lesson.title}`}
                onClick={() => onRegenerate(lesson)}>Regenerate</button>
            )}
          </div>
        )}
      </div>
      {lesson.question && <p id={promptId} className="lesson-prompt" hidden={!promptOpen}>{lesson.question}</p>}
      {scenes.length > 0 && (
        <aside className="lesson-sources" aria-label="Sources for this lesson">
          <h3>Sources</h3>
          <p className="visually-hidden" aria-live="polite">
            {current >= 0 ? `Now playing part ${current + 1} of ${scenes.length}` : ''}
          </p>
          <ol>
            {scenes.map((scene, index) => (
              <li key={scene.id} className={index === current ? 'current' : undefined} aria-current={index === current ? 'step' : undefined}>
                <button type="button" className="scene-seek" onClick={() => seek(scene)}>
                  Part {index + 1} · {formatDuration(scene.startSeconds)}–{formatDuration(scene.endSeconds)}
                </button>
                <ul>
                  {scene.sources.map(source => (
                    <li key={`${source.documentId}:${source.page}`}>
                      <span>{sourceName(source.documentId)} · Page {source.page}</span>
                      <button type="button" className="link-button" onClick={() => setPdf(source)}
                        aria-label={`Open ${sourceName(source.documentId)} at page ${source.page}`}>Open page</button>
                      {source.hasLink && (
                        <button type="button" className="link-button" onClick={() => void openSource(source.documentId)}
                          aria-label={`Open ${sourceName(source.documentId)} in Brightspace`}>Open in Brightspace</button>
                      )}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ol>
          {feedback && <p role="alert">{feedback}</p>}
        </aside>
      )}
      {pdf && (
        <PdfPane courseId={lesson.courseId} documentId={pdf.documentId} page={pdf.page} title={sourceName(pdf.documentId)}
          read={desktop!.readLecturePdf}
          onClose={() => setPdf(undefined)}
          onOpenBrightspace={pdf.hasLink ? () => void openSource(pdf.documentId) : undefined} />
      )}
      {desktop && (
        <StudyPanel videoId={lesson.videoId} desktop={desktop} sourceName={sourceName}
          openPage={source => setPdf({ ...source, hasLink: !!detail?.scenes.some(scene => scene.sources.some(s => s.documentId === source.documentId && s.hasLink)) })} />
      )}
    </div>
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

export function LessonLibrary({ desktop, refreshKey, courseTitle, reconnect, onRegenerate, courseId, onItems, onAsk }: {
  desktop: LessonLibraryAdapter & PlayerApi;
  refreshKey: number;
  courseTitle: (courseId: string) => string | undefined;
  reconnect: () => void;
  onRegenerate?: (lesson: LessonVideo) => void;
  /** CA-713: only this course's lessons. */
  courseId?: string;
  /** Every lesson in the library after each load, for counts elsewhere. */
  onItems?: (lessons: LessonVideo[]) => void;
  onAsk?: () => void;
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
        onItems?.(result.value);
        const mine = courseId ? result.value.filter(item => item.courseId === courseId) : result.value;
        setLibrary({ status: 'ready', items: mine });
        setSelected(id => mine.some(item => item.videoId === id) ? id : mine[0]?.videoId);
      } else if (result.error.code === 'session_expired') reconnect();
      else setLibrary({ status: 'error', message: result.error.message });
    }).catch(() => { if (current) setLibrary({ status: 'error', message: 'Your lessons could not be loaded.' }); });
    return () => { current = false; };
  }, [desktop, refreshKey, attempt, reconnect, courseId]); // eslint-disable-line react-hooks/exhaustive-deps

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
  const empty = library.status === 'ready' && items.length === 0;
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
      {!empty && (
        <div className="lesson-library-header">
          <h2 id="lessons-heading">{courseId ? 'Lessons' : 'My lessons'}</h2>
          <button type="button" className="secondary" onClick={() => setAttempt(value => value + 1)}>Refresh lessons</button>
        </div>
      )}
      {library.status === 'loading' && <p role="status">Loading your lessons…</p>}
      {library.status === 'error' && <p role="alert">{library.message}</p>}
      {empty && (
        <div className="lesson-empty">
          <h2 id="lessons-heading">No lessons yet</h2>
          <p>Ask a question to make your first lesson.</p>
          {onAsk && <button type="button" onClick={onAsk}>Ask a question</button>}
        </div>
      )}
      {current && (
        <LessonPlayer key={current.videoId} lesson={current} label={name(current)} desktop={desktop}
          refreshKey={refreshKey + attempt} onRegenerate={onRegenerate} />
      )}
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
                  <span className="hint">{courseId ? '' : `${courseTitle(lesson.courseId) ?? 'Course lesson'} · `}{formatDate(lesson.createdAt)} · {formatDuration(lesson.durationSeconds)}</span>
                </button>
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
