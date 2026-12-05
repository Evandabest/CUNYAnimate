import { useEffect, useId, useRef, useState, type ReactNode } from 'react';

/** A disclosure menu: a button that shows a short list of actions. Escape or a click outside closes it. */
export function Menu({ label, children, className }: { label: ReactNode; children: ReactNode; className?: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [open]);

  return (
    <div ref={root} className={`menu ${className ?? ''}`}
      onKeyDown={event => { if (event.key === 'Escape' && open) { setOpen(false); button.current?.focus(); } }}
      onClick={event => { if ((event.target as HTMLElement).closest('.menu-list button')) setOpen(false); }}>
      <button ref={button} type="button" className="menu-button" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        {label}<span className="chevron" aria-hidden="true" />
      </button>
      {/* Kept in the page while closed (hidden) so its actions keep one identity. */}
      <div id={id} className="menu-list" hidden={!open}>{children}</div>
    </div>
  );
}

/** Tabs with arrow-key movement; every panel stays mounted so work in one tab survives a switch. */
export function Tabs<T extends string>({ label, tabs, active, onChange, idPrefix }: {
  label: string;
  tabs: { id: T; label: ReactNode }[];
  active: T;
  onChange: (id: T) => void;
  idPrefix: string;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  return (
    <div role="tablist" aria-label={label} className="tabs">
      {tabs.map((tab, index) => (
        <button key={tab.id} ref={node => { refs.current[index] = node; }} type="button" role="tab"
          id={`${idPrefix}-tab-${tab.id}`} aria-controls={`${idPrefix}-panel-${tab.id}`} aria-selected={tab.id === active}
          tabIndex={tab.id === active ? 0 : -1} onClick={() => onChange(tab.id)}
          onKeyDown={event => {
            const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
            const edge = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : -1;
            if (!step && edge < 0) return;
            event.preventDefault();
            const next = edge >= 0 ? edge : (index + step + tabs.length) % tabs.length;
            onChange(tabs[next].id);
            refs.current[next]?.focus();
          }}>
          {tab.label}
        </button>
      ))}
    </div>
  );
}

export function TabPanel({ idPrefix, id, active, children, className }: {
  idPrefix: string; id: string; active: boolean; children: ReactNode; className?: string;
}) {
  return (
    <div role="tabpanel" id={`${idPrefix}-panel-${id}`} aria-labelledby={`${idPrefix}-tab-${id}`} hidden={!active}
      tabIndex={-1} className={`tab-panel ${className ?? ''}`}>
      {children}
    </div>
  );
}
