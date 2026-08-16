import { useState, useEffect } from 'react';
import type { GlucoseReading, PumpStatus, BolusEvent } from '../types/glucose';
import { formatTimestampFull, getTimeSince, calculateAverageBG, calculateTimeInRange } from '../utils/glucose';
import { ThemeSwitcher } from './ThemeSwitcher';

interface Props {
  currentReading: GlucoseReading | null;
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

export function TopBar({ history, iob, dailyCarbs, status }: Pick<Props, 'history' | 'iob' | 'dailyCarbs'> & { status: 'connected' | 'connecting' | 'disconnected' }) {
  // Always calculate from last 24h regardless of chart time range
  // eslint-disable-next-line react-hooks/purity -- time-window anchor; freshness comes from re-renders on new readings
  const cutoff24h = Date.now() - 24 * 60 * 60 * 1000;
  const last24h = history.filter(r => r.timestamp.getTime() >= cutoff24h);
  const avgBG = calculateAverageBG(last24h);
  const tir = calculateTimeInRange(last24h);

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
        <ThemeSwitcher />
        <div className="flex items-center gap-1.5">
          <div className="w-2 h-2 rounded-full animate-pulse" style={{ background: statusColor, boxShadow: `0 0 6px ${statusColor}` }} />
          <span className="text-sm" style={{ color: 'var(--text-muted)' }}>{statusLabel}</span>
        </div>
      </div>
    </div>
  );
}

export function BottomBar({ pumpStatus, lastBolus }: Pick<Props, 'pumpStatus' | 'lastBolus'>) {
  // re-render every 15s so getTimeSince stays fresh
  const [, setTick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setTick(t => t + 1), 15000);
    return () => clearInterval(timer);
  }, []);

  const bolusText = lastBolus
    ? `${lastBolus.units}U${lastBolus.carbs ? ` (${lastBolus.carbs}g)` : ''} · ${getTimeSince(lastBolus.timestamp)}`
    : '---';

  const batteryText = pumpStatus.batteryPercent !== null ? `${pumpStatus.batteryPercent}%` : '---';
  const insulinText = pumpStatus.insulinRemaining !== null ? `${pumpStatus.insulinRemaining}U` : '---';
  const chargeText = pumpStatus.lastChargeTime ? formatTimestampFull(pumpStatus.lastChargeTime) : '---';
  const siteText = pumpStatus.lastSiteChange ? formatTimestampFull(pumpStatus.lastSiteChange) : '---';
  const uploadText = pumpStatus.lastUploadTime ? formatTimestampFull(pumpStatus.lastUploadTime) : '---';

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
        <span>Site Changed: {siteText}</span>
        <span style={{ color: 'var(--border)' }}>|</span>
        <span>Pump Data Retrieved: {uploadText}</span>
      </div>
    </div>
  );
}