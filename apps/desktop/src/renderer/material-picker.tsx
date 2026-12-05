import { useEffect, useRef, useState } from 'react';
import type { CourseDocument, DesktopApi } from '../shared/desktop';

type ItemStatus = { state: 'indexed' } | { state: 'syncing' } | { state: 'queued' } | { state: 'failed'; message: string };

const CONCURRENCY = 2;

interface MaterialPickerProps {
  desktop: DesktopApi;
  courseId: string;
  materials: CourseDocument[];
  reconnect: () => void;
  onIndexedChange: (indexed: ReadonlySet<string>) => void;
  /** Bumped by the parent after a single-lecture review synced a PDF. */
  refreshKey: number;
}

export function MaterialPicker({ desktop, courseId, materials, reconnect, onIndexedChange, refreshKey }: MaterialPickerProps) {
  const pdfs = materials.filter(document => document.supported);
  const [status, setStatus] = useState<Record<string, ItemStatus>>({});
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [loadError, setLoadError] = useState('');
  const [running, setRunning] = useState(false);
  const [summary, setSummary] = useState('');
  const stop = useRef(false);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; stop.current = true; };
  }, []);

  useEffect(() => {
    let current = true;
    void desktop.listIndexedMaterials(courseId).then(result => {
      if (!current) return;
      if (!result.ok) {
        if (result.error.code === 'session_expired') reconnect();
        else setLoadError(result.error.message);
        return;
      }
      setLoadError('');
      setStatus(previous => {
        const next = { ...previous };
        for (const item of result.value) next[item.documentId] = { state: 'indexed' };
        return next;
      });
    }).catch(() => { if (current) setLoadError('Could not read the local material index.'); });
    return () => { current = false; };
  }, [desktop, courseId, reconnect, refreshKey]);

  const indexed = new Set(pdfs.filter(document => status[document.documentId]?.state === 'indexed').map(d => d.documentId));
  const indexedKey = [...indexed].sort().join('|');
  useEffect(() => { onIndexedChange(indexed); }, [indexedKey]); // eslint-disable-line react-hooks/exhaustive-deps

  async function download(ids: string[]) {
    if (running || ids.length === 0) return;
    stop.current = false;
    setRunning(true);
    setSummary('');
    setStatus(previous => ({ ...previous, ...Object.fromEntries(ids.map(id => [id, { state: 'queued' } as ItemStatus])) }));
    const queue = [...ids];
    let done = 0;
    let failed = 0;
    let expired = false;
    async function worker() {
      while (queue.length && !stop.current && mounted.current) {
        const id = queue.shift()!;
        setStatus(previous => ({ ...previous, [id]: { state: 'syncing' } }));
        let next: ItemStatus;
        try {
          const result = await desktop.syncMaterial(courseId, id);
          if (result.ok) next = { state: 'indexed' };
          else {
            if (result.error.code === 'session_expired') { expired = true; stop.current = true; }
            next = { state: 'failed', message: result.error.message };
          }
        } catch {
          next = { state: 'failed', message: 'Could not download this lecture.' };
        }
        if (next.state === 'indexed') ++done; else ++failed;
        if (mounted.current) setStatus(previous => ({ ...previous, [id]: next }));
      }
    }
    await Promise.all(Array.from({ length: Math.min(CONCURRENCY, ids.length) }, worker));
    if (!mounted.current) return;
    // Anything still queued after Stop goes back to its previous unsynced state.
    setStatus(previous => Object.fromEntries(Object.entries(previous).filter(([, value]) => value.state !== 'queued')));
    setRunning(false);
    setSelected(new Set());
    const stopped = queue.length > 0;
    setSummary(`Indexed ${done} lecture${done === 1 ? '' : 's'}${failed ? `, ${failed} failed` : ''}${stopped ? `, ${queue.length} not started` : ''}.`);
    if (expired) reconnect();
  }

  if (pdfs.length === 0) return null;
  const missing = pdfs.filter(document => !indexed.has(document.documentId)).map(document => document.documentId);
  const toggle = (id: string) => setSelected(previous => {
    const next = new Set(previous);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });

  return (
    <section className="material-picker" aria-labelledby="materials-heading">
      <h3 id="materials-heading">Lecture materials</h3>
      <p role="status" className="hint">
        {indexed.size} of {pdfs.length} lecture PDFs indexed on this device. <strong>Entire course</strong> searches indexed lectures only.
      </p>
      {loadError && <p role="alert">{loadError}</p>}
      <div className="material-actions">
        <button type="button" disabled={running || missing.length === 0} onClick={() => void download(missing)}>
          {missing.length === 0 ? 'All lectures indexed' : `Download all (${missing.length})`}
        </button>
        <button type="button" className="secondary" disabled={running || selected.size === 0}
          onClick={() => void download([...selected])}>Download selected ({selected.size})</button>
        {running && <button type="button" className="secondary" onClick={() => { stop.current = true; }}>Stop</button>}
      </div>
      {summary && <p role="status">{summary}</p>}
      <details>
        <summary>Choose lectures</summary>
        <fieldset disabled={running}>
          <legend className="visually-hidden">Lectures to download</legend>
          <ul>
            {pdfs.map(document => {
              const item = status[document.documentId];
              return (
                <li key={document.documentId}>
                  <label>
                    <input type="checkbox" checked={selected.has(document.documentId)} onChange={() => toggle(document.documentId)} />
                    <span>{document.modulePath.length ? `${document.modulePath.join(' › ')} › ` : ''}{document.title}</span>
                  </label>
                  {item && <span className={`material-state ${item.state}`}>
                    {item.state === 'indexed' ? 'Indexed' : item.state === 'syncing' ? 'Downloading…' : item.state === 'queued' ? 'Queued' : item.message}
                  </span>}
                </li>
              );
            })}
          </ul>
        </fieldset>
      </details>
    </section>
  );
}
