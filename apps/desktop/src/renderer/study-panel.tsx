import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { PdfFrame } from './pdf-frame';
import { notesMarkdown, type Cited, type LessonLibraryAdapter, type LessonStudy, type QuizQuestion, type StudyKind, type StudyNotes } from '../shared/desktop';

export type StudyApi = Pick<LessonLibraryAdapter, 'getStudy' | 'writeStudy' | 'copyText' | 'readNotesPdf'>;

type State =
  | { status: 'loading' }
  | { status: 'empty' }
  | { status: 'writing' }
  | { status: 'ready'; study: LessonStudy }
  | { status: 'error'; message: string; previous?: LessonStudy };

const KINDS: { kind: StudyKind; label: string }[] = [{ kind: 'notes', label: 'Notes' }, { kind: 'quiz', label: 'Quiz' }];

/** CA-712: notes and a quiz for one lesson, each written on request and kept. */
export function StudyPanel({ videoId, desktop, sourceName, openPage }: {
  videoId: string;
  desktop: StudyApi;
  sourceName: (documentId: string) => string;
  openPage: (source: Cited) => void;
}) {
  const [kind, setKind] = useState<StudyKind>('notes');
  const [states, setStates] = useState<Record<StudyKind, State>>({ notes: { status: 'loading' }, quiz: { status: 'loading' } });
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    let live = true;
    setStates({ notes: { status: 'loading' }, quiz: { status: 'loading' } });
    for (const { kind: each } of KINDS) {
      void desktop.getStudy(videoId, each).then(result => {
        if (!live) return;
        const next: State = !result.ok ? { status: 'error', message: result.error.message }
          : result.value ? { status: 'ready', study: result.value } : { status: 'empty' };
        setStates(current => ({ ...current, [each]: next }));
      }).catch(() => {});
    }
    return () => { live = false; };
  }, [desktop, videoId]);

  async function write(which: StudyKind) {
    const previous = states[which].status === 'ready' ? (states[which] as { study: LessonStudy }).study : undefined;
    setStates(current => ({ ...current, [which]: { status: 'writing' } }));
    const result = await desktop.writeStudy(videoId, which).catch(() => undefined);
    setStates(current => ({ ...current, [which]: result?.ok ? { status: 'ready', study: result.value }
      : { status: 'error', message: result?.error.message ?? 'Could not write this. Try again.', previous } }));
  }

  function onTabKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    event.preventDefault();
    const next = (index + (event.key === 'ArrowRight' ? 1 : KINDS.length - 1)) % KINDS.length;
    setKind(KINDS[next].kind);
    tabs.current[next]?.focus();
  }

  const state = states[kind];
  const noun = kind === 'notes' ? 'notes' : 'a quiz';
  return (
    <section className="study" aria-label="Study this lesson">
      <div role="tablist" aria-label="Study material" className="tabs">
        {KINDS.map((item, index) => (
          <button key={item.kind} ref={node => { tabs.current[index] = node; }} type="button" role="tab"
            id={`study-tab-${item.kind}`} aria-controls={`study-panel-${item.kind}`} aria-selected={kind === item.kind}
            tabIndex={kind === item.kind ? 0 : -1} onClick={() => setKind(item.kind)} onKeyDown={event => onTabKey(event, index)}>
            {item.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`study-panel-${kind}`} aria-labelledby={`study-tab-${kind}`} className="study-body">
        {state.status === 'loading' && <p className="hint">Loading…</p>}
        {state.status === 'empty' && (
          <div className="study-empty">
            <p>{kind === 'notes'
              ? 'Get typeset study notes from this lesson’s sources: key points, diagrams and a worked example, each with its page.'
              : 'Check yourself with five multiple-choice questions from this lesson’s sources.'}</p>
            <button type="button" onClick={() => void write(kind)}>{kind === 'notes' ? 'Write notes' : 'Make a quiz'}</button>
          </div>
        )}
        {state.status === 'writing' && (
          <p role="status" className="study-writing"><span className="spinner" aria-hidden="true" />{kind === 'notes' ? 'Writing and typesetting notes from this lesson’s sources. This takes up to a minute or two.' : `Writing ${noun} from this lesson’s sources. This takes about half a minute.`}</p>
        )}
        {state.status === 'error' && (
          <div className="study-empty">
            <p role="alert">{state.message}</p>
            <button type="button" onClick={() => void write(kind)}>Try again</button>
          </div>
        )}
        {state.status === 'ready' && state.study.kind === 'notes' && (
          <Notes key={state.study.createdAt} notes={state.study.content} sourceName={sourceName} openPage={openPage}
            rewrite={() => void write('notes')} copyText={desktop.copyText}
            loadPdf={state.study.hasPdf ? () => desktop.readNotesPdf(videoId) : undefined} />
        )}
        {state.status === 'ready' && state.study.kind === 'quiz' && (
          <Quiz key={state.study.createdAt} questions={state.study.content.questions} sourceName={sourceName}
            openPage={openPage} rewrite={() => void write('quiz')} />
        )}
      </div>
    </section>
  );
}

function PageLink({ source, sourceName, openPage }: { source: Cited; sourceName: (id: string) => string; openPage: (s: Cited) => void }) {
  return (
    <button type="button" className="link-button cite" onClick={() => openPage(source)}
      aria-label={`Open ${sourceName(source.documentId)} at page ${source.page}`}>p. {source.page}</button>
  );
}

function Notes({ notes, sourceName, openPage, rewrite, copyText, loadPdf }: {
  notes: StudyNotes; sourceName: (id: string) => string; openPage: (s: Cited) => void; rewrite: () => void;
  copyText: StudyApi['copyText'];
  /** CA-716: present when the notes were typeset from LaTeX. */
  loadPdf?: () => ReturnType<StudyApi['readNotesPdf']>;
}) {
  const [copied, setCopied] = useState('');
  const [view, setView] = useState<'typeset' | 'text'>(loadPdf ? 'typeset' : 'text');
  // A stable loader, so switching views does not fetch the PDF again.
  const load = useCallback(() => loadPdf!(), []); // eslint-disable-line react-hooks/exhaustive-deps
  async function copy(text: string, what: string) {
    const result = await copyText(text).catch(() => undefined);
    setCopied(result?.ok ? `${what} copied.` : 'Could not copy. Select the notes and copy them instead.');
  }
  return (
    <article className="notes">
      <div className="study-actions">
        {loadPdf && (
          <div className="segmented" role="group" aria-label="Show notes as">
            <button type="button" aria-pressed={view === 'typeset'} onClick={() => setView('typeset')}>Typeset</button>
            <button type="button" aria-pressed={view === 'text'} onClick={() => setView('text')}>Text</button>
          </div>
        )}
        <button type="button" onClick={() => void copy(notesMarkdown(notes, sourceName), 'Notes (Markdown)')}>Copy notes</button>
        {notes.latex && <button type="button" className="secondary" onClick={() => void copy(notes.latex!, 'LaTeX source')}>Copy LaTeX</button>}
        <button type="button" className="secondary" onClick={rewrite}>Rewrite notes</button>
        <span role="status" className="hint">{copied}</span>
      </div>
      {loadPdf && view === 'typeset' ? (
        <div className="notes-pdf"><PdfFrame load={load} title={`${notes.title} (typeset notes)`} loadingText="Opening the typeset notes…" /></div>
      ) : <NotesText notes={notes} sourceName={sourceName} openPage={openPage} />}
      {!loadPdf && notes.latex === null && <p className="hint">These notes have no typeset version. Rewrite them to typeset again.</p>}
    </article>
  );
}

function NotesText({ notes, sourceName, openPage }: { notes: StudyNotes; sourceName: (id: string) => string; openPage: (s: Cited) => void }) {
  const example = notes.workedExample;
  return (
    <div className="notes-text">
      <h4>{notes.title}</h4>
      <p>{notes.summary}</p>
      <h5>Key points</h5>
      <ul>
        {notes.keyPoints.map((point, index) => (
          <li key={index}>{point.text} <PageLink source={point} sourceName={sourceName} openPage={openPage} /></li>
        ))}
      </ul>
      <h5>Worked example</h5>
      <p>{example.problem} <PageLink source={example} sourceName={sourceName} openPage={openPage} /></p>
      <ol>{example.steps.map((step, index) => <li key={index}>{step}</li>)}</ol>
      <p><strong>Answer:</strong> {example.answer}</p>
    </div>
  );
}

function Quiz({ questions, sourceName, openPage, rewrite }: {
  questions: QuizQuestion[]; sourceName: (id: string) => string; openPage: (s: Cited) => void; rewrite: () => void;
}) {
  const [answers, setAnswers] = useState<(number | undefined)[]>(() => questions.map(() => undefined));
  const answered = answers.filter(answer => answer !== undefined).length;
  const score = answers.filter((answer, index) => answer === questions[index].answerIndex).length;
  return (
    <div className="quiz">
      <p className="quiz-score" role="status">
        {answered < questions.length ? `${answered} of ${questions.length} answered` : `You got ${score} of ${questions.length} right.`}
      </p>
      <ol>
        {questions.map((question, index) => {
          const chosen = answers[index];
          const done = chosen !== undefined;
          return (
            <li key={index} className="quiz-question">
              <p id={`quiz-q-${index}`} className="quiz-prompt">{question.prompt}</p>
              <div role="group" aria-labelledby={`quiz-q-${index}`} className="quiz-choices">
                {question.choices.map((choice, option) => {
                  const mark = !done ? '' : option === question.answerIndex ? 'right' : option === chosen ? 'wrong' : '';
                  return (
                    <button key={option} type="button" className={`quiz-choice ${mark}`} aria-pressed={chosen === option}
                      aria-disabled={done} onClick={() => { if (!done) setAnswers(current => current.map((a, i) => i === index ? option : a)); }}>
                      <span className="quiz-letter" aria-hidden="true">{'ABCD'[option]}</span>{choice}
                      {mark === 'right' && <span className="visually-hidden"> (correct answer)</span>}
                      {mark === 'wrong' && <span className="visually-hidden"> (your answer, incorrect)</span>}
                    </button>
                  );
                })}
              </div>
              {done && (
                <p className="quiz-feedback" role="status">
                  <strong>{chosen === question.answerIndex ? 'Correct.' : 'Not quite.'}</strong> {question.explanation}{' '}
                  <PageLink source={question} sourceName={sourceName} openPage={openPage} />
                </p>
              )}
            </li>
          );
        })}
      </ol>
      <div className="study-actions">
        <button type="button" className="secondary" disabled={answered === 0}
          onClick={() => setAnswers(questions.map(() => undefined))}>Start over</button>
        <button type="button" className="secondary" onClick={rewrite}>New quiz</button>
      </div>
    </div>
  );
}
