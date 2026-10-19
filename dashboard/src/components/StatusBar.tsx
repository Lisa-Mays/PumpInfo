import type { GlucoseReading, GlucoseRange, PumpStatus, BolusEvent, ConnectionStatus } from '../types/glucose';
import {
  formatTimestampFull, getTimeSinceShort, calculateAverageBG,
  calculateTimeInRange, getBatteryLevel, getInsulinLevel, getUploadLevel,
  isPumpDataStale, pumpDataTime, tandemUpdatesMissed, uploadCadenceText, STATUS_COLORS, type StatusLevel,
  ageTier, AGE_TIER_COLORS,
} from '../utils/glucose';
import { ConnectionHealth } from './ConnectionHealth';
import type { Settings } from '../hooks/useSettings';
import type { SignInRejected } from '../hooks/useBackend';
import { useTick } from '../hooks/useTick';
import { formatGlucose, unitLabel } from '../units';
import { SENSOR_GRACE_HOURS } from '../config';
import { DemoChip } from './ui';

export type Tab = 'home' | 'trends' | 'history';

const TABS: { id: Tab; label: string }[] = [
  { id: 'home', label: 'Home' },
  { id: 'trends', label: 'Trends' },
  { id: 'history', label: 'History' },
];

function Tabs({ tab, onTab }: { tab: Tab; onTab: (t: Tab) => void }) {
  return (
    <div role="tablist" aria-label="Screens" className="flex rounded-lg p-0.5"
      style={{ background: 'var(--pill-bg)', border: '1px solid var(--pill-border)' }}>
      {TABS.map(t => {
        const on = t.id === tab;
        return (
          <button key={t.id} role="tab" aria-selected={on} type="button" onClick={() => onTab(t.id)}
            className="rounded-md border-none cursor-pointer text-[12px] font-medium transition-colors"
            style={{
              padding: '3px 10px', fontFamily: 'var(--font-body)',
              background: on ? 'var(--pill-accent-bg)' : 'transparent',
              color: on ? 'var(--pill-accent-text)' : 'var(--text-secondary)',
              boxShadow: on ? 'inset 0 0 0 1px var(--pill-accent-border)' : 'none',
            }}>
            {t.label}
          </button>
        );
      })}
    </div>
  );
}

interface Props {
  history: GlucoseReading[];
  pumpStatus: PumpStatus;
  lastBolus: BolusEvent | null;
  iob: number | null;
  dailyCarbs: number | null;
}

type PillTone = 'default' | 'accent' | 'warn' | 'danger';

const TONE_STYLES: Record<PillTone, { bg: string; border: string; value: string }> = {
  default: { bg: 'var(--pill-bg)', border: 'var(--pill-border)', value: 'var(--text-primary)' },
  accent: { bg: 'var(--pill-accent-bg)', border: 'var(--pill-accent-border)', value: 'var(--pill-accent-text)' },
  warn: {
    bg: 'color-mix(in srgb, var(--status-warn) 10%, transparent)',
    border: 'color-mix(in srgb, var(--status-warn) 35%, transparent)',
    value: 'var(--status-warn)',
  },
  danger: {
    bg: 'color-mix(in srgb, var(--status-danger) 12%, transparent)',
    border: 'color-mix(in srgb, var(--status-danger) 40%, transparent)',
    value: 'var(--status-danger)',
  },
};

function levelToTone(level: StatusLevel): PillTone {
  return level === 'ok' ? 'default' : level;
}

function Pill({ label, value, unit, tone = 'default', valueColor, title, dim = false }: {
  label: string;
  value: string | number | null;
  unit?: string;
  tone?: PillTone;
  /** overrides the tone's value color (e.g. goal-tinted TIR) */
  valueColor?: string;
  title?: string;
  /** last-known value, no longer current */
  dim?: boolean;
}) {
  const t = TONE_STYLES[tone];
  return (
    <div
      className="surface-pill flex items-center gap-2 px-3.5 py-1.5 rounded-[10px] border transition-colors whitespace-nowrap"
      style={{ background: t.bg, borderColor: t.border, opacity: dim ? 0.55 : 1 }}
      title={title}
    >
      <span className="text-[11px] font-medium uppercase tracking-[0.06em]" style={{ color: 'var(--text-muted)' }}>{label}</span>
      <span className="text-[15px] font-semibold tabular-nums" style={{ color: valueColor ?? t.value }}>
        {value ?? '---'}{unit && <span className="ml-0.5 text-[12px] font-normal" style={{ color: 'var(--text-muted)' }}>{unit}</span>}
      </span>
    </div>
  );
}

function iobTitle(iobTime: Date | null, stale: boolean): string {
  const when = iobTime ? `as of ${getTimeSinceShort(iobTime)} (${formatTimestampFull(iobTime)})` : 'report time unknown';
  return [`Insulin on board, the pump's own number, ${when}`, 'green to 10 min, yellow to 15, red after',
    stale ? 'not current' : null].filter(Boolean).join(' · ');
}

function pumpTitle(base: string, pump: PumpStatus, estimated: boolean, stale: boolean): string {
  const t = pumpDataTime(pump);
  const when = t ? `pump data from ${formatTimestampFull(t)}` : null;
  const how = estimated ? 'estimated: no pump update for over 10 min' : null;
  return [base, how, when, stale ? 'not current' : null].filter(Boolean).join(' · ');
}

export function TopBar({
  history, iob, dailyCarbs, pumpStatus, status, dexcomConnected, tandemConnected, currentReading, ranges,
  alert, rejected, refused, settings, onUpdateSettings, onOpenSettings, healthOpen, setHealthOpen,
  tab, onTab, iobTime, demo, tandemNeedsSignIn, onSignInTandem,
}: Pick<Props, 'history' | 'iob' | 'dailyCarbs' | 'pumpStatus'> & {
  status: ConnectionStatus;
  dexcomConnected: boolean;
  tandemConnected: boolean;
  currentReading: GlucoseReading | null;
  ranges?: GlucoseRange;
  alert: string | null;
  rejected: SignInRejected;
  refused: boolean;
  settings: Settings;
  onUpdateSettings: (patch: Partial<Settings>) => void;
  onOpenSettings: () => void;
  healthOpen: boolean;
  setHealthOpen: (open: boolean | ((o: boolean) => boolean)) => void;
  tab: Tab;
  onTab: (t: Tab) => void;
  /** when the pump reported the iob shown */
  iobTime: Date | null;
  demo: boolean;
  /** tandem ended its sign-in session */
  tandemNeedsSignIn: boolean;
  onSignInTandem: () => void;
}) {
  useTick(15000); // the missed-uploads label below follows the clock, not just new data
  // stats always come from the last 24h regardless of chart time range
  // eslint-disable-next-line react-hooks/purity -- re-renders on new readings keep this fresh
  const cutoff24h = Date.now() - 24 * 60 * 60 * 1000;
  const last24h = history.filter(r => r.timestamp.getTime() >= cutoff24h);
  const avgBG = calculateAverageBG(last24h);
  const tir = calculateTimeInRange(last24h, ranges);
  // 70%+ time-in-range is the standard clinical goal
  const tirColor = tir !== null && tir >= 70 ? 'var(--glucose-in-range)' : undefined;
  const pumpStale = isPumpDataStale(pumpStatus, status === 'connected');
  // more than two tandem uploads missed in a row, whether checks fail or find nothing new
  const tandemMissed = tandemUpdatesMissed(pumpStatus, tandemConnected);
  const lastTandemUpload = pumpStatus.lastUploadTime ?? pumpStatus.dataTime;
  const iobColor = pumpStale ? undefined : AGE_TIER_COLORS[ageTier(iobTime)];

  const statusColor = status === 'connected' ? 'var(--status-ok)'
    : status === 'connecting' ? 'var(--status-warn)'
    : 'var(--status-danger)';
  const statusLabel = status === 'connected' ? 'Live'
    : status === 'connecting' ? 'Connecting…'
    : 'Offline';

  return (
    <div
      className="flex items-center gap-2 pr-4 py-2.5 border-b"
      style={{ background: 'var(--bg-secondary)', borderColor: 'var(--border)', paddingLeft: '12px' }}
    >
      <Pill label="IOB" value={iob} unit="U" tone="accent" dim={pumpStale} valueColor={iobColor}
        title={iobTitle(iobTime, pumpStale)} />
      <Pill label="Avg" value={avgBG == null ? null : formatGlucose(avgBG, settings.units)} unit={unitLabel(settings.units)} title="Average glucose, last 24h" />
      <Pill label="Carbs" value={dailyCarbs} unit="g" dim={pumpStale} title="Carbohydrates today" />
      <Pill label="TIR" value={tir} unit="%" valueColor={tirColor} title="Time in range, last 24h (goal 70%+)" />

      <div className="ml-auto flex items-center gap-2.5 relative">
        {demo && <DemoChip />}
        {tandemNeedsSignIn && !demo && (
          <button onClick={onSignInTandem}
            title="Tandem ended the sign-in session. Pump data stops until you sign in again."
            className="text-[12px] font-semibold rounded-md cursor-pointer"
            style={{
              padding: '3px 8px', color: 'var(--status-danger)',
              background: 'color-mix(in srgb, var(--status-danger) 12%, transparent)',
              border: '1px solid color-mix(in srgb, var(--status-danger) 40%, transparent)',
            }}>
            Sign in to Tandem
          </button>
        )}
        {(pumpStatus.userMode === 'sleep' || pumpStatus.userMode === 'exercise') && (
          <div
            className="surface-pill flex items-center gap-1.5 px-3 py-1 rounded-full border"
            style={{ background: 'var(--pill-accent-bg)', borderColor: 'var(--pill-accent-border)' }}
            title={`Control-IQ ${pumpStatus.userMode} activity`}
          >
            <span className="w-1.5 h-1.5 rounded-full" style={{ background: 'var(--pill-accent-text)' }} />
            <span className="text-[12px] font-semibold" style={{ color: 'var(--pill-accent-text)' }}>
              {pumpStatus.userMode === 'sleep' ? 'Sleep' : 'Exercise'}
            </span>
          </div>
        )}
        {alert && (
          <button
            data-health-toggle
            onClick={() => setHealthOpen(o => !o)}
            title="Connection health"
            className="text-[12px] font-semibold bg-transparent border-none cursor-pointer p-0"
            style={{ color: 'var(--status-danger)' }}
          >
            {alert}
          </button>
        )}
        {tandemMissed && (
          <button
            data-health-toggle
            onClick={() => setHealthOpen(o => !o)}
            title={`Tandem has missed more than two updates in a row${lastTandemUpload ? ` (last upload ${getTimeSinceShort(lastTandemUpload)})` : ''}. Pump values are the last ones received.`}
            className="text-[12px] font-semibold bg-transparent border-none cursor-pointer p-0"
            style={{ color: 'var(--status-danger)' }}
          >
            Disconnected - Stale Data
          </button>
        )}
        {(pumpStatus.controlIq === 'suspended' || pumpStatus.controlIq === 'off') && (
          <span className="text-[12px] font-semibold" style={{ color: 'var(--status-danger)' }}>
            {pumpStatus.controlIq === 'suspended' ? 'CIQ Suspended' : 'CIQ Off'}
          </span>
        )}
        <Tabs tab={tab} onTab={onTab} />
        <button
          onClick={() => onUpdateSettings({ glanceMode: true })}
          aria-label="Glance mode"
          title="Glance mode — huge across-the-room display"
          className="flex items-center rounded-md transition-colors cursor-pointer"
          style={{
            padding: '3px 6px',
            background: 'var(--pill-accent-bg)',
            border: '1px solid var(--pill-accent-border)',
            color: 'var(--pill-accent-text)',
          }}
        >
          <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" />
          </svg>
        </button>
        <button
          onClick={onOpenSettings}
          aria-label="Settings"
          title="Settings"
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
        {(status !== 'connected' || settings.showLiveIndicator) && (
          <button
            data-health-toggle
            onClick={() => setHealthOpen(o => !o)}
            title="Connection health"
            className="flex items-center gap-1.5 bg-transparent border-none cursor-pointer p-0"
          >
            <div className="w-2 h-2 rounded-full" style={{ background: statusColor, boxShadow: `0 0 6px ${status === 'connected' ? 'transparent' : statusColor}` }} />
            <span className="text-[12px]" style={{ color: 'var(--text-muted)' }}>{statusLabel}</span>
          </button>
        )}
        <ConnectionHealth
          open={healthOpen}
          onClose={() => setHealthOpen(false)}
          wsStatus={status}
          dexcomConnected={dexcomConnected}
          tandemConnected={tandemConnected}
          currentReading={currentReading}
          pumpStatus={pumpStatus}
          rejected={rejected}
          refused={refused}
        />
      </div>
    </div>
  );
}

const HOUR_MS = 60 * 60 * 1000;

function formatDaysHours(totalHours: number): string {
  const d = Math.floor(totalHours / 24);
  const h = totalHours % 24;
  if (d > 0) return h > 0 ? `${d}d ${h}h` : `${d}d`;
  return `${h}h`;
}

function getCountdown(due: number): { text: string; overdue: boolean } {
  const diff = due - Date.now();
  if (diff >= 0) {
    if (diff < HOUR_MS) return { text: 'soon', overdue: false };
    return { text: `in ${formatDaysHours(Math.floor(diff / HOUR_MS))}`, overdue: false };
  }
  return { text: `overdue ${formatDaysHours(Math.max(1, Math.floor(-diff / HOUR_MS)))}`, overdue: true };
}

function getSiteCountdown(lastSiteChange: Date | null, intervalDays: number): { text: string; level: StatusLevel } {
  if (!lastSiteChange) return { text: '---', level: 'ok' };
  const due = lastSiteChange.getTime() + intervalDays * 24 * HOUR_MS;
  const c = getCountdown(due);
  if (c.overdue) return { text: c.text, level: 'danger' };
  return { text: c.text, level: due - Date.now() < 12 * HOUR_MS ? 'warn' : 'ok' };
}

// a sensor session: its life (settings > sensor life) plus a 12h grace period
function getSensorCountdown(sessionStart: Date, lifeDays: number): { text: string; level: StatusLevel } {
  const due = sessionStart.getTime() + lifeDays * 24 * HOUR_MS;
  const past = Date.now() - due;
  const grace = SENSOR_GRACE_HOURS * HOUR_MS;
  if (past <= 0) {
    return { text: getCountdown(due).text, level: due - Date.now() < 24 * HOUR_MS ? 'warn' : 'ok' };
  }
  if (past < grace) {
    return { text: `grace ${Math.max(1, Math.ceil((grace - past) / HOUR_MS))}h left`, level: 'warn' };
  }
  return { text: 'expired', level: 'danger' };
}

/** right-cluster status entry, sized like the pills; colored only when it needs attention */
function StatusItem({ label, value, level = 'ok', title, className }: {
  label: string; value: string; level?: StatusLevel; title?: string; className?: string;
}) {
  const color = level === 'ok' ? undefined : STATUS_COLORS[level];
  return (
    <span className={`flex items-baseline gap-1.5 ${className ?? ''}`} title={title}>
      <span className="text-[11px] font-medium uppercase tracking-[0.06em]" style={{ color: color ?? 'var(--text-muted)' }}>{label}</span>
      <span className="text-[15px] font-semibold tabular-nums" style={{ color: color ?? 'var(--text-primary)' }}>{value}</span>
    </span>
  );
}

function Sep({ className }: { className?: string }) {
  return <span aria-hidden className={`text-[15px] ${className ?? ''}`} style={{ color: 'var(--text-muted)', opacity: 0.45 }}>·</span>;
}

export function BottomBar({ pumpStatus, lastBolus, settings, connected }: Pick<Props, 'pumpStatus' | 'lastBolus'> & { settings: Settings; connected: boolean }) {
  useTick(15000); // re-render every 15s so relative times stay fresh
  const pumpStale = isPumpDataStale(pumpStatus, connected);

  const bolusText = lastBolus
    ? `${lastBolus.units}U${lastBolus.carbs ? ` (${lastBolus.carbs}g)` : ''} · ${getTimeSinceShort(lastBolus.timestamp)}`
    : '---';

  const batteryLevel = pumpStatus.batteryPercent !== null ? getBatteryLevel(pumpStatus.batteryPercent) : 'ok';
  const insulinLevel = pumpStatus.insulinRemaining !== null ? getInsulinLevel(pumpStatus.insulinRemaining) : 'ok';

  const siteCountdown = settings.siteDisplay === 'countdown'
    ? getSiteCountdown(pumpStatus.lastSiteChange, settings.siteIntervalDays)
    : null;
  const sensor = pumpStatus.cgmSessionStart ? getSensorCountdown(pumpStatus.cgmSessionStart, settings.sensorDays) : null;
  const dataTime = pumpDataTime(pumpStatus);
  const uploadLevel = dataTime ? getUploadLevel(dataTime, pumpStatus.uploadIntervalMinutes) : 'ok';
  // in a very narrow window, sensor and site make room unless they need attention
  const sensorNarrow = sensor?.level === 'ok' ? 'hide-very-narrow' : undefined;
  const siteNarrow = (siteCountdown?.level ?? 'ok') === 'ok' ? 'hide-very-narrow' : undefined;

  return (
    <div
      className="flex items-center gap-2 pr-4 py-2.5 border-t"
      style={{ background: 'var(--bg-secondary)', borderColor: 'var(--border)', paddingLeft: '12px' }}
    >
      <Pill label="Bolus" value={bolusText} title={lastBolus ? `Last bolus ${formatTimestampFull(lastBolus.timestamp)}` : undefined} />
      {pumpStatus.activeExtendedBolus && (
        <Pill
          label="Extended"
          value={`${pumpStatus.activeExtendedBolus.units}U`}
          tone="accent"
          title={`Extended bolus running since ${formatTimestampFull(pumpStatus.activeExtendedBolus.timestamp)}`}
        />
      )}
      <Pill
        label="Insulin"
        value={pumpStatus.insulinRemaining}
        unit="U"
        tone={levelToTone(insulinLevel)}
        dim={pumpStale}
        title={pumpTitle('Insulin remaining in cartridge', pumpStatus, pumpStatus.insulinEstimated, pumpStale)}
      />
      <Pill
        label="Battery"
        value={pumpStatus.batteryPercent !== null ? `${pumpStatus.batteryPercent}` : null}
        unit="%"
        tone={levelToTone(batteryLevel)}
        dim={pumpStale}
        title={pumpStatus.lastChargeTime ? `Pump battery · charged ${getTimeSinceShort(pumpStatus.lastChargeTime)}` : 'Pump battery'}
      />

      <div className="ml-auto flex items-center gap-3 whitespace-nowrap min-w-0">
        {pumpStatus.lastChargeTime && (
          <>
            <StatusItem className="hide-narrow" label="Charged" value={getTimeSinceShort(pumpStatus.lastChargeTime)}
              title={formatTimestampFull(pumpStatus.lastChargeTime)} />
            <Sep className="hide-narrow" />
          </>
        )}
        {sensor && (
          <>
            <StatusItem className={sensorNarrow} label="Sensor" value={sensor.text} level={sensor.level}
              title={pumpStatus.cgmSessionStart ? `Session started ${formatTimestampFull(pumpStatus.cgmSessionStart)} · ${settings.sensorDays} days + ${SENSOR_GRACE_HOURS}h grace` : undefined} />
            <Sep className={sensorNarrow} />
          </>
        )}
        {siteCountdown ? (
          <StatusItem className={siteNarrow} label="Site" value={siteCountdown.text} level={siteCountdown.level}
            title={pumpStatus.lastSiteChange ? `Last change ${formatTimestampFull(pumpStatus.lastSiteChange)} · every ${settings.siteIntervalDays}d` : undefined} />
        ) : (
          <StatusItem className={siteNarrow} label="Site" value={pumpStatus.lastSiteChange ? getTimeSinceShort(pumpStatus.lastSiteChange) : '---'}
            title={pumpStatus.lastSiteChange ? formatTimestampFull(pumpStatus.lastSiteChange) : undefined} />
        )}
        <Sep className={siteNarrow} />
        <StatusItem label="Pump data" value={dataTime ? getTimeSinceShort(dataTime) : '---'}
          level={uploadLevel}
          title={dataTime ? `Pump data from ${formatTimestampFull(dataTime)} · ${uploadCadenceText(pumpStatus.uploadIntervalMinutes, pumpStatus.uploadRhythmLearning)}` : undefined} />
      </div>
    </div>
  );
}
