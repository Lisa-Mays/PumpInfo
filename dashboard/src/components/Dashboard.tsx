import { useState, useEffect } from 'react';
import type { Backend } from '../hooks/useBackend';
import { isPumpDataStale, iobReportTime, pumpDataTime, rangesFor } from '../utils/glucose';
import { describeGlucose } from '../utils/summary';
import { computeTrend, previousReading } from '../utils/trend';
import { GlucoseDisplay } from './GlucoseDisplay';
import { GlucoseChart, type TimeRange } from './GlucoseChart';
import { GlanceView } from './GlanceView';
import { TopBar, BottomBar, type Tab } from './StatusBar';
import { TrendsView } from './TrendsView';
import { HistoryView } from './HistoryView';
import { SettingsPanel } from './SettingsPanel';
import { DemoBar } from './ui';
import { useSettings } from '../hooks/useSettings';
import { setMinimizeToTray } from '../tray';

const TIME_RANGE_KEY = 'pumpdash_time_range';
const TAB_KEY = 'pumpdash_tab';

interface Props {
  backend: Backend;
  /** tandem's sign-in page, from the "sign in to tandem" alert or settings */
  onSignInTandem: () => void;
  onSignedOutTandem: () => void;
  onDeleted: (problem: string | null) => void;
}

function readSaved<T>(key: string, allowed: readonly T[], fallback: T, parse: (s: string) => T): T {
  try {
    const raw = localStorage.getItem(key);
    if (raw != null) {
      const v = parse(raw);
      if (allowed.includes(v)) return v;
    }
  } catch { /* storage unavailable: default */ }
  return fallback;
}

export function Dashboard({ backend, onSignInTandem, onSignedOutTandem, onDeleted }: Props) {
  const {
    currentReading, glucoseHistory: history, connectionStatus: status, dexcomConnected, tandemConnected,
    glucoseSource, pumpStatus, lastBolus, iob, dailyCarbs, rejected, refused, health,
  } = backend;
  const [timeRange, setTimeRange] = useState<TimeRange>(() => readSaved<TimeRange>(TIME_RANGE_KEY, [3, 6, 12, 24], 12, s => Number(s) as TimeRange));
  const [tab, setTab] = useState<Tab>(() => readSaved(TAB_KEY, ['home', 'trends', 'history'] as const, 'home', s => s as Tab));
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [healthOpen, setHealthOpen] = useState(false);

  useEffect(() => {
    try { localStorage.setItem(TIME_RANGE_KEY, String(timeRange)); } catch { /* not remembered */ }
  }, [timeRange]);
  useEffect(() => {
    try { localStorage.setItem(TAB_KEY, tab); } catch { /* not remembered */ }
  }, [tab]);

  const { settings, update: updateSettings } = useSettings(pumpStatus.siteChangeDays);

  // the shell does the hiding; it starts with the setting off
  useEffect(() => { setMinimizeToTray(settings.minimizeToTray); }, [settings.minimizeToTray]);

  const ranges = rangesFor(pumpStatus.lowThreshold, pumpStatus.highThreshold);
  const units = settings.units;
  const demo = health.demo;

  // the sidebar delta and the trend arrow come from the same pair of readings
  const previous = currentReading ? previousReading(history, currentReading) : null;

  const trend = computeTrend(history, currentReading);
  // the sentence names iob only from current pump data
  const pumpStale = isPumpDataStale(pumpStatus, status === 'connected');
  const summary = describeGlucose(history, currentReading, trend, pumpStale ? null : iob, units);
  const iobTime = iobReportTime(pumpStatus, iob, lastBolus?.timestamp ?? null);
  const tandemNeedsSignIn = !demo && (rejected.tandem || health.tandemAccount?.needsSignIn === true);
  // why a feed stopped, when it's something only the user can fix
  const alert = refused ? 'An old PumpDash backend is running: end pumpdash-backend, then restart PumpDash'
    : rejected.dexcom && !demo ? 'Dexcom sign-in rejected' : null;

  const settingsPanel = settingsOpen && (
    <SettingsPanel
      backend={backend}
      onClose={() => setSettingsOpen(false)}
      onShowHealth={() => setHealthOpen(true)}
      onSignInTandem={() => { setSettingsOpen(false); onSignInTandem(); }}
      onSignedOutTandem={() => { setSettingsOpen(false); onSignedOutTandem(); }}
      onDeleted={onDeleted}
    />
  );

  if (settings.glanceMode) {
    return (
      <div className="h-screen overflow-hidden flex flex-col">
        {demo && <DemoBar />}
        <div className="flex-1 min-h-0">
          <GlanceView
            reading={currentReading}
            status={status}
            trend={trend}
            summary={summary}
            iob={iob}
            iobTime={iobTime}
            pumpStatus={pumpStatus}
            ranges={ranges}
            alert={alert ?? (tandemNeedsSignIn ? 'Tandem sign-in needed' : null)}
            units={units}
            demo={demo}
            onExit={() => updateSettings({ glanceMode: false })}
          />
        </div>
      </div>
    );
  }

  const chart = (
    <GlucoseChart history={history} current={currentReading} timeRange={timeRange} onTimeRangeChange={setTimeRange} ranges={ranges}
      chartEvents={pumpStatus.chartEvents} basalSeries={pumpStatus.basalSeries} pumpDataTime={pumpDataTime(pumpStatus)}
      overlays={settings.overlays} units={units} />
  );

  return (
    <div className="flex flex-col h-screen overflow-hidden">
      {demo && <DemoBar />}
      <TopBar
        history={history} iob={iob} dailyCarbs={dailyCarbs} pumpStatus={pumpStatus} ranges={ranges}
        status={status} dexcomConnected={dexcomConnected} tandemConnected={tandemConnected}
        currentReading={currentReading} alert={alert} rejected={rejected} refused={refused}
        settings={settings} onUpdateSettings={updateSettings} onOpenSettings={() => setSettingsOpen(true)}
        healthOpen={healthOpen} setHealthOpen={setHealthOpen}
        tab={tab} onTab={setTab} iobTime={iobTime} demo={demo}
        tandemNeedsSignIn={tandemNeedsSignIn} onSignInTandem={onSignInTandem}
      />

      {tab === 'home' && (<>
        <div className="flex flex-1 min-h-0">
          <div
            className="flex-shrink-0 flex items-center justify-center px-2"
            style={{ width: 'clamp(176px, 19vw, 224px)', borderRight: '1px solid var(--border)', background: 'var(--bg-sidebar)' }}
          >
            <GlucoseDisplay reading={currentReading} previousReading={previous} status={status} ranges={ranges} source={glucoseSource}
              summary={summary} trend={trend} units={units} demo={demo} />
          </div>

          <div className="flex-1 min-w-0" style={{ padding: '10px 12px' }}>
            <div className="h-full surface-card" style={{ padding: '10px 12px 8px 8px' }}>{chart}</div>
          </div>
        </div>
        <BottomBar pumpStatus={pumpStatus} lastBolus={lastBolus} settings={settings} connected={status === 'connected'} />
      </>)}

      {tab === 'trends' && (
        <TrendsView chart={chart} history={history} current={currentReading} summary={summary} ranges={ranges} units={units} />
      )}

      {tab === 'history' && <HistoryView pumpStatus={pumpStatus} connected={status === 'connected'} />}

      {settingsPanel}
    </div>
  );
}
