import { useState, useEffect, useRef } from 'react';
import type { GlucoseReading, PumpStatus, ConnectionStatus } from '../types/glucose';
import { getTimeSinceShort, formatTimestampFull, STATUS_COLORS, type StatusLevel } from '../utils/glucose';
import { useTick } from '../hooks/useTick';

const API_URL = 'http://127.0.0.1:8765';

interface Props {
  open: boolean;
  onClose: () => void;
  wsStatus: ConnectionStatus;
  dexcomConnected: boolean;
  tandemConnected: boolean;
  currentReading: GlucoseReading | null;
  pumpStatus: PumpStatus;
}

type BackendState = 'checking' | 'running' | 'unreachable';

function Row({ name, level, label, detail, detailTitle }: {
  name: string;
  level: StatusLevel;
  label: string;
  detail?: string | null;
  detailTitle?: string;
}) {
  return (
    <div className="flex flex-col gap-0.5">
      <div className="flex items-center gap-2">
        <span className="text-[13px] font-medium w-24" style={{ color: 'var(--text-primary)' }}>{name}</span>
        <span className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: STATUS_COLORS[level] }} />
        <span className="text-[13px]" style={{ color: level === 'ok' ? 'var(--text-secondary)' : STATUS_COLORS[level] }}>{label}</span>
      </div>
      {detail && (
        <span className="text-[11px] pl-24 ml-2" style={{ color: 'var(--text-muted)' }} title={detailTitle}>
          {detail}
        </span>
      )}
    </div>
  );
}

interface UploadPatterns {
  avg_upload_interval: number | null;
  recent_upload_intervals: number[];
  recent_detections: string[];
  total_detections: number;
}

export function ConnectionHealth({ open, onClose, wsStatus, dexcomConnected, tandemConnected, currentReading, pumpStatus }: Props) {
  const [backend, setBackend] = useState<BackendState>('checking');
  const [demo, setDemo] = useState(false);
  const [patterns, setPatterns] = useState<UploadPatterns | null>(null);
  const [showUploads, setShowUploads] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  useTick(15000); // keep relative times fresh while open

  // probe the backend each time the panel opens
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reset probe state on each open
    setBackend('checking');
    fetch(`${API_URL}/health`)
      .then(r => r.json())
      .then(data => {
        if (cancelled) return;
        setBackend('running');
        setDemo(!!data.demo);
      })
      .catch(() => { if (!cancelled) setBackend('unreachable'); });
    if (tandemConnected) {
      fetch(`${API_URL}/tandem/patterns`)
        .then(r => r.json())
        .then(data => { if (!cancelled && data && !data.error) setPatterns(data); })
        .catch(() => { /* stats are optional, row just stays hidden */ });
    }
    return () => { cancelled = true; };
  }, [open, tandemConnected]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) onClose();
    };
    const onKeyDown = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open, onClose]);

  if (!open) return null;

  // eslint-disable-next-line react-hooks/purity -- useTick re-renders keep ages fresh
  const readingAgeMs = currentReading ? Date.now() - currentReading.timestamp.getTime() : null;
  const dexLevel: StatusLevel = !dexcomConnected ? 'danger'
    : readingAgeMs !== null && readingAgeMs > 15 * 60 * 1000 ? 'warn'
    : 'ok';
  const dexLabel = !dexcomConnected ? 'Not connected'
    : dexLevel === 'warn' ? 'Stale data'
    : 'Connected';

  // eslint-disable-next-line react-hooks/purity -- useTick re-renders keep ages fresh
  const uploadAgeMs = pumpStatus.lastUploadTime ? Date.now() - pumpStatus.lastUploadTime.getTime() : null;
  const tanLevel: StatusLevel = !tandemConnected ? 'danger'
    : uploadAgeMs !== null && uploadAgeMs > 3 * 60 * 60 * 1000 ? 'warn'
    : 'ok';
  const tanLabel = !tandemConnected ? 'Not connected'
    : tanLevel === 'warn' ? 'Upload overdue'
    : 'Connected';

  const wsLevel: StatusLevel = wsStatus === 'connected' ? 'ok' : wsStatus === 'connecting' ? 'warn' : 'danger';
  const wsLabel = wsStatus === 'connected' ? 'Connected' : wsStatus === 'connecting' ? 'Connecting…' : 'Disconnected';

  const beLevel: StatusLevel = backend === 'running' ? 'ok' : backend === 'checking' ? 'warn' : 'danger';
  const beLabel = backend === 'running' ? (demo ? 'Running (demo)' : 'Running') : backend === 'checking' ? 'Checking…' : 'Unreachable';

  return (
    <div
      ref={rootRef}
      className="absolute right-0 rounded-xl"
      style={{
        top: 'calc(100% + 6px)',
        width: '260px',
        padding: '14px',
        background: 'var(--bg-elevated)',
        border: '1px solid var(--border-strong)',
        boxShadow: 'var(--shadow-pop)',
        zIndex: 50,
      }}
    >
      <div className="flex flex-col gap-3">
        <span className="text-xs font-medium uppercase tracking-wide" style={{ color: 'var(--text-muted)' }}>
          Connection health
        </span>
        <Row name="Dexcom" level={dexLevel} label={dexLabel}
          detail={currentReading ? `Last reading: ${getTimeSinceShort(currentReading.timestamp)}` : dexcomConnected ? 'Waiting for data…' : null}
          detailTitle={currentReading ? formatTimestampFull(currentReading.timestamp) : undefined} />
        <Row name="Tandem" level={tanLevel} label={tanLabel}
          detail={pumpStatus.lastUploadTime ? `Last pump data: ${getTimeSinceShort(pumpStatus.lastUploadTime)}` : tandemConnected ? 'Waiting for data…' : null}
          detailTitle={pumpStatus.lastUploadTime ? formatTimestampFull(pumpStatus.lastUploadTime) : undefined} />
        {patterns?.avg_upload_interval != null && (
          <div className="flex flex-col gap-0.5 pl-24 ml-2">
            <button
              type="button"
              className="text-[11px] text-left cursor-pointer bg-transparent border-0 p-0"
              style={{ color: 'var(--text-muted)' }}
              title="How often the pump actually pushes data to Tandem's cloud. Click to see the recent upload times."
              onClick={() => setShowUploads(s => !s)}
            >
              Uploads every ~{Math.round(patterns.avg_upload_interval)} min avg {showUploads ? '▾' : '▸'}
            </button>
            {showUploads && (
              <div className="flex flex-col">
                {patterns.recent_detections.slice(-8).map((iso, i, arr) => {
                  const d = new Date(iso);
                  // gap to the previous shown detection, when available
                  const prev = i > 0 ? new Date(arr[i - 1]) : null;
                  const gapMin = prev ? Math.round((d.getTime() - prev.getTime()) / 60000) : null;
                  return (
                    <span key={iso} className="text-[11px] tabular-nums" style={{ color: 'var(--text-muted)' }}
                      title={formatTimestampFull(d)}>
                      {d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}
                      {gapMin != null && gapMin > 0 && gapMin < 240 ? ` · ${gapMin}m gap` : ''}
                    </span>
                  );
                })}
              </div>
            )}
          </div>
        )}
        <Row name="Backend" level={beLevel} label={beLabel} />
        <Row name="WebSocket" level={wsLevel} label={wsLabel} />
        <div style={{ height: '1px', background: 'var(--border)' }} />
        <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>PumpDash v{__APP_VERSION__}</span>
      </div>
    </div>
  );
}
