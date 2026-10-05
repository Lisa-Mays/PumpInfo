import { useState, useRef, useEffect } from 'react';
import type { Settings } from '../hooks/useSettings';

interface Props {
  settings: Settings;
  onUpdate: (patch: Partial<Settings>) => void;
  onDisconnect: () => void;
  onShowHealth: () => void;
}

const DAY_OPTIONS = Array.from({ length: 10 }, (_, i) => i + 1);

const OVERLAY_OPTIONS = [
  ['basal', 'Basal rate'],
  ['boluses', 'Food boluses'],
  ['corrections', 'Corrections'],  // manual and auto
  ['suspends', 'Suspends'],
  ['siteChanges', 'Site changes'],
] as const;

export function SettingsMenu({ settings, onUpdate, onDisconnect, onShowHealth }: Props) {
  const [open, setOpen] = useState(false);
  const [confirmDisconnect, setConfirmDisconnect] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  return (
    <div ref={rootRef} className="relative flex items-center">
      <button
        onClick={() => { setConfirmDisconnect(false); setOpen(o => !o); }}
        aria-label="Settings"
        aria-expanded={open}
        className="flex items-center rounded-md transition-colors cursor-pointer"
        style={{
          padding: '3px 6px',
          background: 'var(--pill-accent-bg)',
          border: '1px solid var(--pill-accent-border)',
          color: 'var(--accent)',
        }}
      >
        <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="12" r="3" />
          <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
        </svg>
      </button>

      {open && (
        <div
          className="absolute right-0 rounded-xl"
          style={{
            top: 'calc(100% + 6px)',
            width: '232px',
            // a short window (the 400px-tall default) would cut the menu off
            maxHeight: 'calc(100vh - 56px)',
            overflowY: 'auto',
            padding: '12px',
            background: 'var(--bg-elevated)',
            border: '1px solid var(--border-strong)',
            boxShadow: 'var(--shadow-pop)',
            zIndex: 50,
          }}
        >
          <div className="flex flex-col gap-2">
            <span className="text-xs font-medium" style={{ color: 'var(--text-muted)' }}>Site change display</span>
            <label className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: 'var(--text-primary)' }}>
              <input
                type="radio"
                name="siteDisplay"
                checked={settings.siteDisplay === 'last'}
                onChange={() => onUpdate({ siteDisplay: 'last' })}
                style={{ accentColor: 'var(--accent)' }}
              />
              Last change
            </label>
            <label className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: 'var(--text-primary)' }}>
              <input
                type="radio"
                name="siteDisplay"
                checked={settings.siteDisplay === 'countdown'}
                onChange={() => onUpdate({ siteDisplay: 'countdown' })}
                style={{ accentColor: 'var(--accent)' }}
              />
              Countdown to next
            </label>
            {settings.siteDisplay === 'countdown' && (
              <label className="flex items-center justify-between gap-2 text-sm" style={{ color: 'var(--text-primary)' }}>
                Days between site changes
                <select
                  value={settings.siteIntervalDays}
                  onChange={e => onUpdate({ siteIntervalDays: Number(e.target.value) })}
                  className="text-[10px] font-medium rounded-md cursor-pointer"
                  style={{
                    padding: '2px 6px',
                    background: 'var(--pill-accent-bg)',
                    border: '1px solid var(--pill-accent-border)',
                    color: 'var(--accent)',
                    fontFamily: 'var(--font-body)',
                    outline: 'none',
                  }}
                >
                  {DAY_OPTIONS.map(d => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
              </label>
            )}
            <label className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: 'var(--text-primary)', marginTop: '4px' }}>
              <input
                type="checkbox"
                checked={settings.showLiveIndicator}
                onChange={e => onUpdate({ showLiveIndicator: e.target.checked })}
                style={{ accentColor: 'var(--accent)' }}
              />
              Show Live indicator
            </label>
            <span className="text-xs font-medium" style={{ color: 'var(--text-muted)', marginTop: '6px' }}>Chart overlays</span>
            {OVERLAY_OPTIONS.map(([key, label]) => (
              <label key={key} className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: 'var(--text-primary)' }}>
                <input
                  type="checkbox"
                  checked={settings.overlays[key]}
                  onChange={e => onUpdate({ overlays: { ...settings.overlays, [key]: e.target.checked } })}
                  style={{ accentColor: 'var(--accent)' }}
                />
                {label}
              </label>
            ))}

            <div style={{ height: '1px', background: 'var(--border)', margin: '8px 0 4px' }} />
            <button
              onClick={() => { setOpen(false); onShowHealth(); }}
              className="text-left text-sm bg-transparent border-none cursor-pointer transition-colors"
              style={{ color: 'var(--text-secondary)', padding: '2px 0' }}
              onMouseEnter={e => { e.currentTarget.style.color = 'var(--text-primary)'; }}
              onMouseLeave={e => { e.currentTarget.style.color = 'var(--text-secondary)'; }}
            >
              Connection health…
            </button>
            {confirmDisconnect ? (
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs" style={{ color: 'var(--text-secondary)' }}>Sign out of accounts?</span>
                <div className="flex gap-1.5">
                  <button
                    onClick={() => { setOpen(false); onDisconnect(); }}
                    className="text-xs font-medium px-2 py-1 rounded-md cursor-pointer"
                    style={{
                      color: 'var(--status-danger)',
                      background: 'color-mix(in srgb, var(--status-danger) 12%, transparent)',
                      border: '1px solid color-mix(in srgb, var(--status-danger) 40%, transparent)',
                    }}
                  >
                    Disconnect
                  </button>
                  <button
                    onClick={() => setConfirmDisconnect(false)}
                    className="text-xs px-2 py-1 rounded-md cursor-pointer bg-transparent"
                    style={{ color: 'var(--text-muted)', border: '1px solid var(--border)' }}
                  >
                    Cancel
                  </button>
                </div>
              </div>
            ) : (
              <button
                onClick={() => setConfirmDisconnect(true)}
                className="text-left text-sm bg-transparent border-none cursor-pointer transition-colors"
                style={{ color: 'var(--text-secondary)', padding: '2px 0' }}
                onMouseEnter={e => { e.currentTarget.style.color = 'var(--status-danger)'; }}
                onMouseLeave={e => { e.currentTarget.style.color = 'var(--text-secondary)'; }}
              >
                Disconnect accounts…
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
