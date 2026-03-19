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
      className="flex items-center gap-1 px-2.5 py-0.5 rounded-md border"
      style={{
        background: accent ? 'var(--pill-accent-bg)' : 'var(--pill-bg)',
        borderColor: accent ? 'var(--pill-accent-border)' : 'var(--pill-border)',
      }}
    >
      <span className="text-[10px]" style={{ color: 'var(--text-muted)' }}>{label}</span>
      <span
        className="text-xs font-medium tabular-nums"
        style={{ color: accent ? 'var(--pill-accent-text)' : 'var(--text-primary)' }}
      >
        {value ?? '---'}{unit && <span className="ml-0.5 text-[10px]" style={{ color: 'var(--text-muted)' }}>{unit}</span>}
      </span>
    </div>
  );
}

export function TopBar({ history, iob, dailyCarbs }: Pick<Props, 'history' | 'iob' | 'dailyCarbs'>) {
  const avgBG = calculateAverageBG(history);
  const tir = calculateTimeInRange(history);

  return (
    <div
      className="flex items-center gap-1.5 px-3 py-1.5 border-b"
      style={{ background: 'var(--bg-secondary)', borderColor: 'var(--border)' }}
    >
      <Pill label="IOB" value={iob !== null ? `${iob}` : null} unit="U" accent />
      <Pill label="Avg BG" value={avgBG} unit="" />
      <Pill label="Carbs" value={dailyCarbs} unit="g" />
      <Pill label="TIR" value={tir} unit="%" />

      <div className="ml-auto flex items-center gap-3">
        <ThemeSwitcher />
        <div className="flex items-center gap-1">
          <div className="w-1.5 h-1.5 rounded-full animate-pulse" style={{ background: 'var(--glucose-in-range)', boxShadow: '0 0 6px var(--glucose-in-range)' }} />
          <span className="text-[10px]" style={{ color: 'var(--text-muted)' }}>Live</span>
        </div>
      </div>
    </div>
  );
}

export function BottomBar({ pumpStatus, lastBolus }: Pick<Props, 'pumpStatus' | 'lastBolus'>) {
  const bolusText = lastBolus
    ? `${lastBolus.units}U${lastBolus.carbs ? ` (${lastBolus.carbs}g)` : ''} · ${getTimeSince(lastBolus.timestamp)}`
    : '---';

  const batteryText = pumpStatus.batteryPercent !== null ? `${pumpStatus.batteryPercent}%` : '---';
  const insulinText = pumpStatus.insulinRemaining !== null ? `${pumpStatus.insulinRemaining}U` : '---';
  const chargeText = pumpStatus.lastChargeTime ? formatTimestampFull(pumpStatus.lastChargeTime) : '---';
  const siteText = pumpStatus.lastSiteChange ? formatTimestampFull(pumpStatus.lastSiteChange) : '---';
  const uploadText = pumpStatus.lastUploadTime ? getTimeSince(pumpStatus.lastUploadTime) : '---';

  return (
    <div
      className="flex items-center gap-1.5 px-3 py-1.5 border-t"
      style={{ background: 'var(--bg-secondary)', borderColor: 'var(--border)' }}
    >
      <Pill label="Bolus" value={bolusText} />
      <Pill label="Insulin" value={insulinText} />
      <Pill label="Battery" value={batteryText} />

      <div className="ml-auto flex items-center gap-2 text-[10px]" style={{ color: 'var(--text-muted)' }}>
        <span>Charged: {chargeText}</span>
        <span style={{ color: 'var(--border)' }}>|</span>
        <span>Site: {siteText}</span>
        <span style={{ color: 'var(--border)' }}>|</span>
        <span>Upload: {uploadText}</span>
      </div>
    </div>
  );
}