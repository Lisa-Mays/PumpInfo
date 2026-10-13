import { useEffect, useRef, useState, type FocusEvent, type ReactNode } from 'react';
import { isTauri } from '@tauri-apps/api/core';
import { getCurrentWindow } from '@tauri-apps/api/window';

const BAR_HEIGHT = 32;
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
  const barRef = useRef<HTMLDivElement>(null);
  const [appWindow] = useState(getCurrentWindow);

  useEffect(() => {
    const hideSoon = () => {
      clearTimeout(hideTimer.current);
      hideTimer.current = window.setTimeout(() => setShown(false), HIDE_DELAY_MS);
    };
    // driven by the pointer's height on the page, not by entering and leaving
    // the bar: a quick flick through the top edge never enters it, and would
    // leave it down over the status at the top of the dashboard
    const onMove = (e: MouseEvent) => {
      if (e.clientY <= TRIGGER_PX) {
        clearTimeout(hideTimer.current);
        setShown(true);
      } else if (e.clientY <= BAR_HEIGHT) {
        clearTimeout(hideTimer.current); // back over the bar before it hid
      } else if (!barRef.current?.contains(document.activeElement)) {
        hideSoon();
      }
    };
    document.addEventListener('mousemove', onMove);
    document.documentElement.addEventListener('mouseleave', hideSoon);
    // a failed query keeps the icon it has
    const syncMaximized = () => { appWindow.isMaximized().then(setMaximized, () => {}); };
    syncMaximized();
    const unlisten = appWindow.onResized(syncMaximized);
    return () => {
      document.removeEventListener('mousemove', onMove);
      document.documentElement.removeEventListener('mouseleave', hideSoon);
      unlisten.then(off => off(), () => { /* never subscribed */ });
      clearTimeout(hideTimer.current);
    };
  }, [appWindow]);

  // keyboard focus (tab) shows the bar too; buttons don't take focus on click
  const onFocus = () => {
    clearTimeout(hideTimer.current);
    setShown(true);
  };
  const onBlur = (e: FocusEvent) => {
    if (!e.currentTarget.contains(e.relatedTarget)) setShown(false);
  };

  return (
    <div
      ref={barRef}
      data-tauri-drag-region="deep"
      className="fixed inset-x-0 top-0 flex items-center select-none"
      style={{
        height: BAR_HEIGHT,
        zIndex: 80,
        background: 'var(--bg-elevated)',
        borderBottom: '1px solid var(--border-strong)',
        // off while hidden, or it shows as a dark band along the top edge
        boxShadow: shown ? 'var(--shadow-pop)' : 'none',
        transform: shown ? 'translateY(0)' : 'translateY(-100%)',
        transition: 'transform 0.15s ease',
      }}
      onFocus={onFocus}
      onBlur={onBlur}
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
      // a clicked button keeping focus would re-show the bar on every refocus of the window
      onMouseDown={e => e.preventDefault()}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      className="flex h-full w-11 items-center justify-center border-none cursor-pointer transition-colors"
      style={{
        background: hover ? (danger ? '#c42b1c' : 'color-mix(in srgb, var(--text-primary) 12%, transparent)') : 'transparent',
        color: hover && danger ? '#fff' : 'var(--text-secondary)',
      }}
    >
      <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.1">
        {children}
      </svg>
    </button>
  );
}
