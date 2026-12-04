import { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { DesktopApi, DesktopStatus } from '../shared/desktop';

declare global {
  interface Window {
    desktop: DesktopApi;
  }
}

function Desktop({ desktop }: { desktop: DesktopApi }) {
  const [status, setStatus] = useState<DesktopStatus>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    async function loadStatus() {
      try {
        setStatus(await desktop.getStatus());
      } catch (error) {
        console.error('Could not load the desktop status.', error);
        setFailed(true);
      }
    }
    void loadStatus();
  }, [desktop]);

  const message = status ? 'Desktop app ready' : 'Starting desktop app…';
  return (
    <main>
      <h1>CUNYAnimate</h1>
      <p role="status">{failed ? 'Could not load the desktop status. Restart the app to retry.' : message}</p>
      {status && (
        <section aria-labelledby="course-label">
          <h2 id="course-label">Sample course</h2>
          <p data-course-title>{status.course.title}</p>
        </section>
      )}
    </main>
  );
}

createRoot(document.getElementById('root')!).render(<Desktop desktop={window.desktop} />);
