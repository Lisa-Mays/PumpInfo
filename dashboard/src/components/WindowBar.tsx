import { useEffect, useRef, useState, type ReactNode } from 'react';
import { isTauri } from '@tauri-apps/api/core';
import { getCurrentWindow } from '@tauri-apps/api/window';

const HIDE_DELAY_MS = 400;
// the pointer this close to the top shows the bar. the outermost few pixels
// can belong to the window's resize border, so the zone reaches past them
const TRIGGER_PX = 12;

/**
 * The window has no system title bar (decorations off), so the whole screen
 * goes to the dashboard. Pointing at the top edge slides this bar down to
 * move, maximize, minimize or close the window.
 */
export function WindowBar() {
  return isTauri() ? <Bar /> : null;
}

function Bar() {
  const [shown, setShown] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const hideTimer = useRef<number | undefined>(undefined);
  const [appWindow] = useState(getCurrentWindow);

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (e.clientY <= TRIGGER_PX) {
        clearTimeout(hideTimer.current);
        setShown(true);
      }
    };
    document.addEventListener('mousemove', onMove);
    // a failed query keeps the icon it has
    const syncMaximized = () => { appWindow.isMaximized().then(setMaximized, () => {}); };
    syncMaximized();
    const unlisten = appWindow.onResized(syncMaximized);
    return () => {
      document.removeEventListener('mousemove', onMove);
      unlisten.then(off => off(), () => { /* never subscribed */ });
      clearTimeout(hideTimer.current);
    };
  }, [appWindow]);

  const show = () => {
    clearTimeout(hideTimer.current);
    setShown(true);
  };
  const hideSoon = () => {
    clearTimeout(hideTimer.current);
    hideTimer.current = window.setTimeout(() => setShown(false), HIDE_DELAY_MS);
  };

  return (
    <div
      data-tauri-drag-region="deep"
      className="fixed inset-x-0 top-0 flex items-center select-none"
      style={{
        height: 32,
        zIndex: 80,
        background: 'var(--bg-elevated)',
        borderBottom: '1px solid var(--border-strong)',
        // off while hidden, or it shows as a dark band along the top edge
        boxShadow: shown ? 'var(--shadow-pop)' : 'none',
        transform: shown ? 'translateY(0)' : 'translateY(-100%)',
        transition: 'transform 0.15s ease',
      }}
      onMouseEnter={show}
      onMouseLeave={hideSoon}
      onFocus={show}
      onBlur={hideSoon}
    >
      <span className="pl-3 text-[12px] font-medium" style={{ color: 'var(--text-muted)' }}>PumpDash</span>
      <div className="ml-auto flex h-full">
        <BarButton label="Minimize" onClick={() => appWindow.minimize()}>
          <path d="M2 6h8" />
        </BarButton>
        <BarButton label={maximized ? 'Restore' : 'Maximize'} onClick={() => appWindow.toggleMaximize()}>
          {maximized
            ? <><rect x="2" y="4" width="6" height="6" /><path d="M4 4V2h6v6H8" /></>
            : <rect x="2" y="2" width="8" height="8" />}
        </BarButton>
        <BarButton label="Close" danger onClick={() => appWindow.close()}>
          <path d="M2.5 2.5l7 7M9.5 2.5l-7 7" />
        </BarButton>
      </div>
    </div>
  );
}

function BarButton({ label, danger = false, onClick, children }: {
  label: string;
  danger?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  const [hover, setHover] = useState(false);
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      className="flex h-full w-11 items-center justify-center border-none cursor-pointer transition-colors"
      style={{
        background: hover ? (danger ? '#c42b1c' : 'var(--pill-bg)') : 'transparent',
        color: hover && danger ? '#fff' : 'var(--text-secondary)',
      }}
    >
      <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.1">
        {children}
      </svg>
    </button>
  );
}
