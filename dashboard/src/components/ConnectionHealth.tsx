import { useState, useEffect, useRef } from 'react';
import type { GlucoseReading, PumpStatus, ConnectionStatus } from '../types/glucose';
import {
  getTimeSinceShort, formatTimestampFull, getUploadLevel, isReadingStale, pumpDataTime, tandemUpdatesMissed, uploadSpreadText,
  STATUS_COLORS, type StatusLevel,
} from '../utils/glucose';
import { useTick } from '../hooks/useTick';
import { apiFetch } from '../api';
import type { SignInRejected } from '../hooks/useBackend';

interface Props {
  open: boolean;
  onClose: () => void;
  wsStatus: ConnectionStatus;
  dexcomConnected: boolean;
  tandemConnected: boolean;
  currentReading: GlucoseReading | null;
  pumpStatus: PumpStatus;
  rejected: SignInRejected;
  refused: boolean;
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
  /** the learned upload period in minutes, what the poller schedules by; null until 3 gaps */
  typical_upload_interval?: number | null;
  /** how early / late uploads land against the period (10th / 90th percentile, seconds); null until learned */
  upload_early_s?: number | null;
  upload_late_s?: number | null;
  recent_upload_intervals: number[];
  recent_detections: string[];
  total_detections: number;
}

// mounted only while open, so every open starts a fresh backend probe
export function ConnectionHealth({ open, ...rest }: Props) {
  return open ? <HealthPanel {...rest} /> : null;
}

function HealthPanel({
  onClose, wsStatus, dexcomConnected, tandemConnected, currentReading, pumpStatus, rejected, refused,
}: Omit<Props, 'open'>) {
  const [backend, setBackend] = useState<BackendState>('checking');
  const [demo, setDemo] = useState(false);
  const [patterns, setPatterns] = useState<UploadPatterns | null>(null);
  const [showUploads, setShowUploads] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  useTick(15000); // keep relative times fresh

  useEffect(() => {
    let cancelled = false;
    apiFetch('/health')
      .then(r => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then(data => {
        if (cancelled) return;
        setBackend('running');
        setDemo(!!data.demo);
      })
      .catch(() => { if (!cancelled) setBackend('unreachable'); });
    if (tandemConnected) {
      apiFetch('/tandem/patterns')
        .then(r => r.json())
        .then(data => { if (!cancelled && data && !data.error) setPatterns(data); })
        .catch(() => { /* stats are optional, row just stays hidden */ });
    }
    return () => { cancelled = true; };
  }, [tandemConnected]);

  useEffect(() => {
    const onPointerDown = (e: MouseEvent) => {
      const target = e.target as Element;
      // the toggle button lives outside the panel and closes it on its own click
      if (target.closest?.('[data-health-toggle]')) return;
      if (rootRef.current && !rootRef.current.contains(target)) onClose();
    };
    const onKeyDown = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [onClose]);

  const dexLevel: StatusLevel = !dexcomConnected || rejected.dexcom ? 'danger'
    : currentReading && isReadingStale(currentReading) ? 'warn'
    : 'ok';
  const dexLabel = !dexcomConnected ? 'Not connected'
    : rejected.dexcom ? 'Password rejected'
    : dexLevel === 'warn' ? 'Stale data'
    : 'Connected';

  const dataTime = pumpDataTime(pumpStatus);
  const tandemMissed = tandemUpdatesMissed(pumpStatus, tandemConnected);
  const tanLevel: StatusLevel = !tandemConnected || rejected.tandem || tandemMissed ? 'danger'
    : dataTime ? getUploadLevel(dataTime, pumpStatus.uploadIntervalMinutes)
    : 'ok';
  // the learned period the poller schedules by; the plain mean before 3 gaps exist
  const uploadEvery = patterns?.typical_upload_interval ?? patterns?.avg_upload_interval ?? null;
  const tanLabel = !tandemConnected ? 'Not connected'
    : rejected.tandem ? 'Password rejected'
    : tandemMissed ? 'Missed 3+ updates'
    : tanLevel !== 'ok' ? 'Upload overdue'
    : 'Connected';

  const wsLevel: StatusLevel = wsStatus === 'connected' ? 'ok' : wsStatus === 'connecting' ? 'warn' : 'danger';
  const wsLabel = wsStatus === 'connected' ? 'Connected' : wsStatus === 'connecting' ? 'Connecting…' : 'Disconnected';

  const beLevel: StatusLevel = refused ? 'danger' : backend === 'running' ? 'ok' : backend === 'checking' ? 'warn' : 'danger';
  const beLabel = refused ? 'Port held by another process'
    : backend === 'running' ? (demo ? 'Running (demo)' : 'Running') : backend === 'checking' ? 'Checking…' : 'Unreachable';

  return (
    <div
      ref={rootRef}
      className="absolute right-0 rounded-xl"
      style={{
        top: 'calc(100% + 6px)',
        width: '260px',
        maxHeight: 'calc(100vh - 56px)',
        overflowY: 'auto',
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
          detail={rejected.dexcom ? 'Disconnect, then sign in again'
            : currentReading ? `Last reading: ${getTimeSinceShort(currentReading.timestamp)}` : dexcomConnected ? 'Waiting for data…' : null}
          detailTitle={currentReading ? formatTimestampFull(currentReading.timestamp) : undefined} />
        <Row name="Tandem" level={tanLevel} label={tanLabel}
          detail={rejected.tandem ? 'Disconnect, then sign in again'
            : dataTime ? `Last pump data: ${getTimeSinceShort(dataTime)}` : tandemConnected ? 'Waiting for data…' : null}
          detailTitle={dataTime ? formatTimestampFull(dataTime) : undefined} />
        {patterns && uploadEvery != null && (
          <div className="flex flex-col gap-0.5 pl-24 ml-2">
            <button
              type="button"
              className="text-[11px] text-left cursor-pointer bg-transparent border-0 p-0"
              style={{ color: 'var(--text-muted)' }}
              title="How often the pump actually pushes data to Tandem's cloud, and how far either side of that it usually lands. Click to see the recent upload times."
              onClick={() => setShowUploads(s => !s)}
            >
              Uploads every ~{Math.round(uploadEvery)} min
              {patterns.typical_upload_interval == null ? ' avg' : uploadSpreadText(patterns.upload_early_s, patterns.upload_late_s)}
              {' '}{showUploads ? '▾' : '▸'}
            </button>
            {showUploads && (
              <div className="flex flex-col">
                {patterns.recent_detections.slice(-8).map((iso, i, arr) => {
                  const d = new Date(iso);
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
