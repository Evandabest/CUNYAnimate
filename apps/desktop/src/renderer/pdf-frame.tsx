import { useEffect, useState } from 'react';
import type { WorkspaceResult } from '../shared/desktop';

/** A PDF in Chromium's viewer from bytes main hands over (shown from a blob URL), at an optional page. */
export function PdfFrame({ load, page, title, loadingText = 'Opening the PDF…' }: {
  load: () => Promise<WorkspaceResult<Uint8Array>>;
  page?: number;
  title: string;
  loadingText?: string;
}) {
  const [file, setFile] = useState<{ status: 'loading' } | { status: 'ready'; url: string } | { status: 'error'; message: string }>({ status: 'loading' });
  useEffect(() => {
    let live = true;
    let url: string | undefined;
    setFile({ status: 'loading' });
    void load().then(result => {
      if (!live) return;
      if (!result.ok) { setFile({ status: 'error', message: result.error.message }); return; }
      url = URL.createObjectURL(new Blob([new Uint8Array(result.value)], { type: 'application/pdf' }));
      setFile({ status: 'ready', url });
    }).catch(() => { if (live) setFile({ status: 'error', message: 'Could not open this PDF.' }); });
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [load]);
  if (file.status === 'loading') return <p className="pdf-status" role="status">{loadingText}</p>;
  if (file.status === 'error') return <p className="pdf-status" role="alert">{file.message}</p>;
  const src = page ? `${file.url}#page=${page}` : file.url;
  return <iframe key={src} className="pdf-frame" title={page ? `${title}, page ${page}` : title} src={src} />;
}
