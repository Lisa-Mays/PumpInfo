import { useState, useEffect } from 'react';
import type { GlucoseReading, PumpStatus, BolusEvent, ConnectionStatus, GlucoseSource } from '../types/glucose';
import { DEFAULT_RANGES } from '../utils/glucose';
import { describeGlucose } from '../utils/summary';
import { computeTrend } from '../utils/trend';
import { GlucoseDisplay } from './GlucoseDisplay';
import { GlucoseChart, type TimeRange } from './GlucoseChart';
import { GlanceView } from './GlanceView';
import { TopBar, BottomBar } from './StatusBar';
import { useSettings } from '../hooks/useSettings';

interface Props {
  currentReading: GlucoseReading | null;
  history: GlucoseReading[];
  status: ConnectionStatus;
  wsStatus: ConnectionStatus;
  dexcomConnected: boolean;
  tandemConnected: boolean;
  glucoseSource: GlucoseSource;
  pumpStatus: PumpStatus;
  lastBolus: BolusEvent | null;
  iob: number | null;
  dailyCarbs: number | null;
  onDisconnect: () => void;
  onRequestHistory: (hours: number) => void;
}

export function Dashboard({
  currentReading, history, status, wsStatus, dexcomConnected, tandemConnected,
  glucoseSource, pumpStatus, lastBolus, iob, dailyCarbs, onDisconnect, onRequestHistory,
}: Props) {
  const [timeRange, setTimeRange] = useState<TimeRange>(() => {
    try {
      const saved = localStorage.getItem('pumpdash_time_range');
      if (saved && [3, 6, 12, 24].includes(Number(saved))) return Number(saved) as TimeRange;
    } catch {}
    return 12;
  });

  useEffect(() => {
    try { localStorage.setItem('pumpdash_time_range', String(timeRange)); } catch {}
  }, [timeRange]);

  const { settings, update: updateSettings } = useSettings(pumpStatus.siteChangeDays);

  // always fetch 24h so TIR/avg BG stay consistent regardless of chart range
  useEffect(() => {
    onRequestHistory(24);
  }, [onRequestHistory]);

  // pump-profile thresholds override the defaults when the pump reports them
  const ranges = {
    ...DEFAULT_RANGES,
    ...(pumpStatus.highThreshold ? { high: pumpStatus.highThreshold } : {}),
    ...(pumpStatus.lowThreshold ? { low: pumpStatus.lowThreshold } : {}),
  };

  // reading immediately before the current one (for the sidebar delta).
  // scan back for the newest strictly-older sample rather than assuming the
  // tail of history lines up with the current reading — a pump-relayed point
  // can sit at or past it, which used to silently blank the delta.
  const previousReading = (() => {
    if (!currentReading) return null;
    const now = currentReading.timestamp.getTime();
    for (let i = history.length - 1; i >= 0; i--) {
      if (history[i].timestamp.getTime() < now) return history[i];
    }
    return null;
  })();

  const trend = computeTrend(history, currentReading);
  const summary = describeGlucose(history, currentReading, iob);

  if (settings.glanceMode) {
    return (
      <div className="h-screen overflow-hidden">
        <GlanceView
          reading={currentReading}
          history={history}
          iob={iob}
          pumpStatus={pumpStatus}
          ranges={ranges}
          onExit={() => updateSettings({ glanceMode: false })}
        />
      </div>
    );
  }

  return (
    <div className="flex flex-col h-screen overflow-hidden">
      <TopBar
        history={history} iob={iob} dailyCarbs={dailyCarbs} pumpStatus={pumpStatus} ranges={ranges}
        status={status === 'error' ? 'disconnected' : status}
        wsStatus={wsStatus} dexcomConnected={dexcomConnected} tandemConnected={tandemConnected}
        currentReading={currentReading}
        settings={settings} onUpdateSettings={updateSettings} onDisconnect={onDisconnect}
      />

      <div className="flex flex-1 min-h-0">
        <div
          className="flex-shrink-0 flex items-center justify-center px-2"
          style={{ width: 'clamp(176px, 19vw, 224px)', borderRight: '1px solid var(--border)', background: 'var(--bg-sidebar)' }}
        >
          <GlucoseDisplay reading={currentReading} previousReading={previousReading} status={status} ranges={ranges} source={glucoseSource} summary={summary} trend={trend} />
        </div>

        <div className="flex-1 min-w-0" style={{ padding: '10px 12px' }}>
          <div className="h-full surface-card" style={{ padding: '10px 12px 8px 8px' }}>
            <GlucoseChart history={history} current={currentReading} timeRange={timeRange} onTimeRangeChange={setTimeRange} ranges={ranges}
              chartEvents={pumpStatus.chartEvents} basalSeries={pumpStatus.basalSeries} overlays={settings.overlays} />
          </div>
        </div>
      </div>

      <BottomBar pumpStatus={pumpStatus} lastBolus={lastBolus} settings={settings} />
    </div>
  );
}
