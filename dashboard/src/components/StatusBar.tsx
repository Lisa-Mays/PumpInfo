import type { GlucoseReading, GlucoseRange, PumpStatus, BolusEvent, ConnectionStatus } from '../types/glucose';
import { formatTimestampFull, getTimeSince, calculateAverageBG, calculateTimeInRange } from '../utils/glucose';
import { ThemeSwitcher } from './ThemeSwitcher';
import { SettingsMenu } from './SettingsMenu';
import type { Settings } from '../hooks/useSettings';
import { useTick } from '../hooks/useTick';

interface Props {
  history: GlucoseReading[];
  pumpStatus: PumpStatus;
  lastBolus: BolusEvent | null;
  iob: number | null;
  dailyCarbs: number | null;
}

function Pill({ label, value, unit, accent }: { label: string; value: string | number | null; unit?: string; accent?: boolean }) {
  return (
    <div
      className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg border"
      style={{
        background: accent ? 'var(--pill-accent-bg)' : 'var(--pill-bg)',
        borderColor: accent ? 'var(--pill-accent-border)' : 'var(--pill-border)',
      }}
    >
      <span className="text-sm" style={{ color: 'var(--text-muted)' }}>{label}</span>
      <span
        className="text-base font-semibold tabular-nums"
        style={{ color: accent ? 'var(--pill-accent-text)' : 'var(--text-primary)' }}
      >
        {value ?? '---'}{unit && <span className="ml-0.5 text-sm" style={{ color: 'var(--text-muted)' }}>{unit}</span>}
      </span>
    </div>
  );
}

export function TopBar({ history, iob, dailyCarbs, pumpStatus, status, ranges, settings, onUpdateSettings }: Pick<Props, 'history' | 'iob' | 'dailyCarbs' | 'pumpStatus'> & { status: Exclude<ConnectionStatus, 'error'>; ranges?: GlucoseRange; settings: Settings; onUpdateSettings: (patch: Partial<Settings>) => void }) {
  // stats always come from the last 24h regardless of chart time range
  // eslint-disable-next-line react-hooks/purity -- re-renders on new readings keep this fresh
  const cutoff24h = Date.now() - 24 * 60 * 60 * 1000;
  const last24h = history.filter(r => r.timestamp.getTime() >= cutoff24h);
  const avgBG = calculateAverageBG(last24h);
  const tir = calculateTimeInRange(last24h, ranges);

  const statusColor = status === 'connected' ? 'var(--glucose-in-range)'
    : status === 'connecting' ? 'var(--glucose-high)'
    : 'var(--glucose-urgent)';
  const statusLabel = status === 'connected' ? 'Live'
    : status === 'connecting' ? 'Connecting…'
    : 'Offline';

  return (
    <div
      className="flex items-center gap-2.5 pr-4 py-3 border-b"
      style={{ background: 'var(--bg-secondary)', borderColor: 'var(--border)', paddingLeft: '12px' }}
    >
      <Pill label="IOB" value={iob !== null ? `${iob}` : null} unit="U" accent />
      <Pill label="Avg BG" value={avgBG} unit="" />
      <Pill label="Carbs" value={dailyCarbs} unit="g" />
      <Pill label="TIR" value={tir} unit="%" />

      <div className="ml-auto flex items-center gap-3">
        {(pumpStatus.userMode === 'sleep' || pumpStatus.userMode === 'exercise') && (
          <div
            className="flex items-center px-3 py-1 rounded-lg border"
            style={{ background: 'var(--pill-accent-bg)', borderColor: 'var(--pill-accent-border)' }}
          >
            <span className="text-sm font-semibold" style={{ color: 'var(--pill-accent-text)' }}>
              {pumpStatus.userMode === 'sleep' ? 'Sleep' : 'Exercise'}
            </span>
          </div>
        )}
        {(pumpStatus.controlIq === 'suspended' || pumpStatus.controlIq === 'off') && (
          <span className="text-sm" style={{ color: 'var(--glucose-urgent)' }}>
            {pumpStatus.controlIq === 'suspended' ? 'CIQ Suspended' : 'CIQ Off'}
          </span>
        )}
        <SettingsMenu settings={settings} onUpdate={onUpdateSettings} />
        <ThemeSwitcher />
        {(status !== 'connected' || settings.showLiveIndicator) && (
          <div className="flex items-center gap-1.5">
            <div className="w-2 h-2 rounded-full" style={{ background: statusColor, boxShadow: `0 0 6px ${statusColor}` }} />
            <span className="text-sm" style={{ color: 'var(--text-muted)' }}>{statusLabel}</span>
          </div>
        )}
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

function getSiteCountdown(lastSiteChange: Date | null, intervalDays: number): { text: string; overdue: boolean } {
  if (!lastSiteChange) return { text: '---', overdue: false };
  return getCountdown(lastSiteChange.getTime() + intervalDays * 24 * HOUR_MS);
}

// g7 session: 10 days plus a 12h grace period
function getSensorCountdown(sessionStart: Date): { text: string; color?: string } {
  const due = sessionStart.getTime() + 10 * 24 * HOUR_MS;
  const past = Date.now() - due;
  if (past <= 0) return { text: getCountdown(due).text };
  if (past < 12 * HOUR_MS) {
    return { text: `grace ${Math.max(1, Math.ceil((12 * HOUR_MS - past) / HOUR_MS))}h left`, color: 'var(--glucose-high)' };
  }
  return { text: 'expired', color: 'var(--glucose-urgent)' };
}

export function BottomBar({ pumpStatus, lastBolus, settings }: Pick<Props, 'pumpStatus' | 'lastBolus'> & { settings: Settings }) {
  useTick(15000); // re-render every 15s so getTimeSince stays fresh

  const bolusText = lastBolus
    ? `${lastBolus.units}U${lastBolus.carbs ? ` (${lastBolus.carbs}g)` : ''} · ${getTimeSince(lastBolus.timestamp)}`
    : '---';

  const batteryText = pumpStatus.batteryPercent !== null ? `${pumpStatus.batteryPercent}%` : '---';
  const insulinText = pumpStatus.insulinRemaining !== null ? `${pumpStatus.insulinRemaining}U` : '---';
  const chargeText = pumpStatus.lastChargeTime ? formatTimestampFull(pumpStatus.lastChargeTime) : '---';
  const siteText = pumpStatus.lastSiteChange ? formatTimestampFull(pumpStatus.lastSiteChange) : '---';
  const siteCountdown = settings.siteDisplay === 'countdown'
    ? getSiteCountdown(pumpStatus.lastSiteChange, settings.siteIntervalDays)
    : null;
  const uploadText = pumpStatus.lastUploadTime ? formatTimestampFull(pumpStatus.lastUploadTime) : '---';
  const sensor = pumpStatus.cgmSessionStart ? getSensorCountdown(pumpStatus.cgmSessionStart) : null;

  return (
    <div
      className="flex items-center gap-2.5 pr-4 py-3 border-t"
      style={{ background: 'var(--bg-secondary)', borderColor: 'var(--border)', paddingLeft: '12px' }}
    >
      <Pill label="Last Bolus" value={bolusText} />
      {pumpStatus.activeExtendedBolus && (
        <div
          className="flex items-center gap-1.5 px-3 py-1 rounded-lg border"
          style={{
            background: 'var(--pill-accent-bg)',
            borderColor: 'var(--pill-accent-border)',
          }}
        >
          <span className="text-sm" style={{ color: 'var(--pill-accent-text)' }}>Ext. Bolus</span>
          <span className="text-base font-semibold tabular-nums" style={{ color: 'var(--pill-accent-text)' }}>
            {pumpStatus.activeExtendedBolus.units}U
          </span>
          <span
            className="text-xs px-1.5 py-0.5 rounded"
            style={{ background: 'var(--accent)', color: '#fff', fontSize: '10px' }}
          >
            ACTIVE
          </span>
        </div>
      )}
      <Pill label="Insulin" value={insulinText} />
      <Pill label="Battery" value={batteryText} />

      <div className="ml-auto flex items-center gap-3 text-sm" style={{ color: 'var(--text-muted)' }}>
        <span>Charged: {chargeText}</span>
        <span style={{ color: 'var(--border)' }}>|</span>
        {sensor && (
          <>
            <span style={sensor.color ? { color: sensor.color } : undefined}>Sensor: {sensor.text}</span>
            <span style={{ color: 'var(--border)' }}>|</span>
          </>
        )}
        {siteCountdown ? (
          <span style={siteCountdown.overdue ? { color: 'var(--glucose-urgent)' } : undefined}>
            Site Change: {siteCountdown.text}
          </span>
        ) : (
          <span>Site Changed: {siteText}</span>
        )}
        <span style={{ color: 'var(--border)' }}>|</span>
        <span>Pump Data Retrieved: {uploadText}</span>
      </div>
    </div>
  );
}