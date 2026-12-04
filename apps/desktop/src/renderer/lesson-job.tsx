import { useEffect, useRef, useState } from 'react';
import type { LessonJob, LessonJobsAdapter } from '../shared/desktop';

const stages = {
  planning: 'Planning the lesson',
  synthesis: 'Synthesizing narration',
  rendering: 'Rendering the video',
  validation: 'Checking the video',
};

function status(job: LessonJob) {
  switch (job.state) {
    case 'queued': return 'Lesson queued';
    case 'running': return job.stage ? stages[job.stage] : 'Generating the lesson';
    case 'completed': return 'Lesson completed';
    case 'failed': return 'Lesson generation failed';
    case 'canceled': return 'Lesson generation canceled';
  }
}

export function LessonJobPanel({ initialJob, desktop, reconnect, refreshSources }: {
  initialJob: LessonJob;
  desktop: LessonJobsAdapter;
  reconnect: () => void;
  refreshSources: () => void;
}) {
  const [job, setJob] = useState(initialJob);
  const [busy, setBusy] = useState(false);
  const [pollFailed, setPollFailed] = useState(false);
  const [feedback, setFeedback] = useState('');
  const active = useRef(false);
  const version = useRef(0);
  const running = job.state === 'running' || job.state === 'queued';

  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

  useEffect(() => {
    if (!running || busy || pollFailed) return;
    let current = true;
    const marker = version.current;
    const timer = window.setTimeout(async () => {
      try {
        const result = await desktop.getLessonJob(job.jobId);
        if (!current || marker !== version.current) return;
        if (result.ok) setJob(result.value);
        else if (result.error.code === 'session_expired') reconnect();
        else {
          setPollFailed(true);
          setFeedback(result.error.message);
        }
      } catch {
        if (current && marker === version.current) {
          setPollFailed(true);
          setFeedback('Could not check lesson progress.');
        }
      }
    }, 750);
    return () => { current = false; window.clearTimeout(timer); };
  }, [busy, desktop, job, pollFailed, reconnect, running]);

  async function change(action: LessonJobsAdapter['cancelLessonJob']) {
    if (busy) return;
    ++version.current;
    setBusy(true);
    setFeedback('');
    try {
      const result = await action(job.jobId);
      if (!active.current) return;
      if (result.ok) {
        setJob(result.value);
        setPollFailed(false);
      } else if (result.error.code === 'session_expired') reconnect();
      else if (['preview_refresh_required', 'preview_not_found'].includes(result.error.code)) refreshSources();
      else setFeedback(result.error.message);
    } catch {
      if (active.current) setFeedback('Could not update this lesson. Try again.');
    } finally {
      if (active.current) setBusy(false);
    }
  }

  return (
    <section className="source-preview" aria-labelledby="lesson-job-heading">
      <h3 id="lesson-job-heading">Lesson progress</h3>
      <p role="status">{status(job)} · Attempt {job.attempt}</p>
      {job.error && <p role="alert">{job.error.message}</p>}
      {feedback && <p role="alert">{feedback}</p>}
      {running && <button type="button" className="secondary" disabled={busy} onClick={() => void change(desktop.cancelLessonJob)}>Cancel lesson</button>}
      {running && pollFailed && <button type="button" className="secondary" disabled={busy} onClick={() => {
        setPollFailed(false);
        setFeedback('');
      }}>Check status</button>}
      {(job.state === 'failed' || job.state === 'canceled') && <button type="button" className="secondary" disabled={busy}
        onClick={() => void change(desktop.retryLessonJob)}>Retry lesson</button>}
    </section>
  );
}
