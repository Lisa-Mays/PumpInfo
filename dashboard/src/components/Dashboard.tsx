import { useState, useEffect } from 'react';
import type { GlucoseReading, PumpStatus, BolusEvent, ConnectionStatus, GlucoseSource } from '../types/glucose';
import { DEFAULT_RANGES, pumpDataTime } from '../utils/glucose';
import { describeGlucose } from '../utils/summary';
import { computeTrend, previousReading } from '../utils/trend';
import { GlucoseDisplay } from './GlucoseDisplay';
import { GlucoseChart, type TimeRange } from './GlucoseChart';
import { GlanceView } from './GlanceView';
import { TopBar, BottomBar } from './StatusBar';
import { useSettings } from '../hooks/useSettings';
import type { SignInRejected } from '../hooks/useBackend';

const TIME_RANGE_KEY = 'pumpdash_time_range';

interface Props {
  currentReading: GlucoseReading | null;
  history: GlucoseReading[];
  status: ConnectionStatus;
  dexcomConnected: boolean;
  tandemConnected: boolean;
  glucoseSource: GlucoseSource;
  pumpStatus: PumpStatus;
  lastBolus: BolusEvent | null;
  iob: number | null;
  dailyCarbs: number | null;
  rejected: SignInRejected;
  refused: boolean;
  onDisconnect: () => void;
}

export function Dashboard({
  currentReading, history, status, dexcomConnected, tandemConnected,
  glucoseSource, pumpStatus, lastBolus, iob, dailyCarbs, rejected, refused, onDisconnect,
}: Props) {
  const [timeRange, setTimeRange] = useState<TimeRange>(() => {
    try {
      const saved = Number(localStorage.getItem(TIME_RANGE_KEY));
      if ([3, 6, 12, 24].includes(saved)) return saved as TimeRange;
    } catch { /* storage unavailable: default range */ }
    return 12;
  });

  useEffect(() => {
    try { localStorage.setItem(TIME_RANGE_KEY, String(timeRange)); } catch { /* not remembered */ }
  }, [timeRange]);

  const { settings, update: updateSettings } = useSettings(pumpStatus.siteChangeDays);

  // pump-profile thresholds override the defaults when the pump reports them;
  // the urgent bands stay outside them so an in-range value is never "urgent"
  const high = pumpStatus.highThreshold ?? DEFAULT_RANGES.high;
  const low = pumpStatus.lowThreshold ?? DEFAULT_RANGES.low;
  const ranges = {
    low, high,
    urgentLow: Math.min(DEFAULT_RANGES.urgentLow, low),
    urgentHigh: Math.max(DEFAULT_RANGES.urgentHigh, high),
  };

  // the sidebar delta and the trend arrow come from the same pair of readings
  const previous = currentReading ? previousReading(history, currentReading) : null;

  const trend = computeTrend(history, currentReading);
  const summary = describeGlucose(history, currentReading, trend, iob);
  // why a feed stopped, when it's something only the user can fix
  const rejectedNames = [rejected.dexcom && 'Dexcom', rejected.tandem && 'Tandem'].filter(Boolean);
  const alert = refused ? 'Another copy of PumpDash is running; close it'
    : rejectedNames.length ? `${rejectedNames.join(' and ')} sign-in rejected` : null;

  if (settings.glanceMode) {
    return (
      <div className="h-screen overflow-hidden">
        <GlanceView
          reading={currentReading}
          status={status}
          trend={trend}
          summary={summary}
          iob={iob}
          pumpStatus={pumpStatus}
          ranges={ranges}
          alert={alert}
          onExit={() => updateSettings({ glanceMode: false })}
        />
      </div>
    );
  }

  return (
    <div className="flex flex-col h-screen overflow-hidden">
      <TopBar
        history={history} iob={iob} dailyCarbs={dailyCarbs} pumpStatus={pumpStatus} ranges={ranges}
        status={status} dexcomConnected={dexcomConnected} tandemConnected={tandemConnected}
        currentReading={currentReading} alert={alert} rejected={rejected} refused={refused}
        settings={settings} onUpdateSettings={updateSettings} onDisconnect={onDisconnect}
      />

      <div className="flex flex-1 min-h-0">
        <div
          className="flex-shrink-0 flex items-center justify-center px-2"
          style={{ width: 'clamp(176px, 19vw, 224px)', borderRight: '1px solid var(--border)', background: 'var(--bg-sidebar)' }}
        >
          <GlucoseDisplay reading={currentReading} previousReading={previous} status={status} ranges={ranges} source={glucoseSource} summary={summary} trend={trend} />
        </div>

        <div className="flex-1 min-w-0" style={{ padding: '10px 12px' }}>
          <div className="h-full surface-card" style={{ padding: '10px 12px 8px 8px' }}>
            <GlucoseChart history={history} current={currentReading} timeRange={timeRange} onTimeRangeChange={setTimeRange} ranges={ranges}
              chartEvents={pumpStatus.chartEvents} basalSeries={pumpStatus.basalSeries} pumpDataTime={pumpDataTime(pumpStatus)}
              overlays={settings.overlays} />
          </div>
        </div>
      </div>

      <BottomBar pumpStatus={pumpStatus} lastBolus={lastBolus} settings={settings} connected={status === 'connected'} />
    </div>
  );
}
