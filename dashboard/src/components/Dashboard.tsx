import { useState, useEffect } from 'react';
import type { GlucoseReading, PumpStatus, BolusEvent } from '../types/glucose';
import { GlucoseDisplay } from './GlucoseDisplay';
import { GlucoseChart, type TimeRange } from './GlucoseChart';
import { TopBar, BottomBar } from './StatusBar';

interface Props {
  currentReading: GlucoseReading | null;
  history: GlucoseReading[];
  status: 'connected' | 'connecting' | 'error' | 'disconnected';
  pumpStatus: PumpStatus;
  lastBolus: BolusEvent | null;
  iob: number | null;
  dailyCarbs: number | null;
  onDisconnect: () => void;
  onRequestHistory: (hours: number) => void;
}

export function Dashboard({
  currentReading, history, status, pumpStatus,
  lastBolus, iob, dailyCarbs, onDisconnect, onRequestHistory,
}: Props) {
  const [timeRange, setTimeRange] = useState<TimeRange>(() => {
    try {
      const saved = localStorage.getItem('pumpdash_time_range');
      if (saved && [3, 6, 12, 24].includes(Number(saved))) return Number(saved) as TimeRange;
    } catch {}
    return 12;
  });

  // Persist time range selection
  useEffect(() => {
    try { localStorage.setItem('pumpdash_time_range', String(timeRange)); } catch {}
  }, [timeRange]);

  // always fetch 24h so TIR/avg BG stay consistent regardless of chart range
  useEffect(() => {
    onRequestHistory(24);
  }, [onRequestHistory]);

  return (
    <div className="flex flex-col h-screen overflow-hidden" style={{ background: 'var(--bg-primary)' }}>
      <TopBar history={history} iob={iob} dailyCarbs={dailyCarbs} status={status === 'error' ? 'disconnected' : status} />

      <div className="flex flex-1 min-h-0">
        <div className="w-56 flex-shrink-0 flex flex-col" style={{ borderRight: '1px solid var(--border)', background: 'var(--bg-sidebar)' }}>
          <div className="flex-1 flex items-center justify-center px-2">
            <GlucoseDisplay reading={currentReading} status={status} />
          </div>
          <button onClick={onDisconnect}
            className="mx-3 mb-2 py-1 text-[10px] border border-transparent rounded transition-colors"
            style={{ color: 'var(--text-muted)' }}
            onMouseEnter={e => { e.currentTarget.style.color = 'var(--glucose-urgent)'; e.currentTarget.style.borderColor = 'var(--glucose-urgent)'; }}
            onMouseLeave={e => { e.currentTarget.style.color = 'var(--text-muted)'; e.currentTarget.style.borderColor = 'transparent'; }}
          >
            Disconnect
          </button>
        </div>

        <div className="flex-1 p-2 min-w-0">
          <div className="h-full rounded-xl p-2" style={{ background: 'var(--bg-card)', border: '1px solid var(--border)' }}>
            <GlucoseChart history={history} timeRange={timeRange} onTimeRangeChange={setTimeRange} />
          </div>
        </div>
      </div>

      <BottomBar pumpStatus={pumpStatus} lastBolus={lastBolus} />
    </div>
  );
}