import { useEffect, useRef, useState } from 'react';
import type { GlucoseReading, GlucoseRange, GlucoseZone, PumpStatus, ConnectionStatus } from '../types/glucose';
import {
  getGlucoseColor, getGlucoseZone, getTrendColor, getTimeSinceShort, isReadingStale,
  isPumpDataStale, pumpDataTime, getBatteryLevel, getInsulinLevel, STATUS_COLORS, type StatusLevel,
  ageTier, AGE_TIER_COLORS,
} from '../utils/glucose';
import { formatGlucose, type GlucoseUnits } from '../units';
import { DemoChip } from './ui';
import { UNKNOWN_ARROW, type ComputedTrend } from '../utils/trend';
import { useTick } from '../hooks/useTick';

interface Props {
  reading: GlucoseReading | null;
  status: ConnectionStatus;
  trend: ComputedTrend | null;
  summary: string | null;
  iob: number | null;
  pumpStatus: PumpStatus;
  ranges?: GlucoseRange;
  /** a problem only the user can fix, e.g. a rejected sign-in */
  alert?: string | null;
  onExit: () => void;
  units?: GlucoseUnits;
  demo?: boolean;
  /** when the pump reported the iob shown; its age colours it */
  iobTime?: Date | null;
}

// out-of-range shown in words too, not by color alone
const ZONE_LABEL: Record<GlucoseZone, string | null> = {
  urgentLow: 'URGENT LOW', low: 'LOW', inRange: null, high: 'HIGH', urgentHigh: 'URGENT HIGH',
};

/**
 * Glance Mode: the across-the-room layout. Enormous reading + trend, IOB and
 * pump essentials, nothing else. The background carries a soft glow in the
 * current state color — informative at 15 feet, never an alarm.
 */
export function GlanceView({ reading, status, trend, summary, iob, pumpStatus, ranges, alert, onExit, units = 'mgdl', demo = false, iobTime = null }: Props) {
  useTick(15000);
  const [hintVisible, setHintVisible] = useState(true);
  const hintTimer = useRef<number | undefined>(undefined);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => { if (e.key === 'Escape') onExit(); };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [onExit]);

  // show the exit hint on entry and whenever the mouse moves, then fade it out
  useEffect(() => {
    const showHint = () => {
      setHintVisible(true);
      window.clearTimeout(hintTimer.current);
      hintTimer.current = window.setTimeout(() => setHintVisible(false), 2500);
    };
    showHint();
    document.addEventListener('mousemove', showHint);
    return () => {
      document.removeEventListener('mousemove', showHint);
      window.clearTimeout(hintTimer.current);
    };
  }, []);

  const connected = status === 'connected';
  const isStale = reading ? isReadingStale(reading) : false;
  const dim = isStale || !connected;
  const stateColor = !reading ? 'var(--text-muted)'
    : dim ? 'var(--status-warn)'
    : getGlucoseColor(reading.value, ranges);
  const trendColor = !reading || dim ? stateColor : trend ? getTrendColor(trend.arrow) : 'var(--text-muted)';
  const zoneLabel = reading && !dim ? ZONE_LABEL[getGlucoseZone(reading.value, ranges)] : null;

  const pumpStale = isPumpDataStale(pumpStatus, connected);
  const pumpColor = (level: StatusLevel) =>
    pumpStale ? 'var(--text-muted)' : level === 'ok' ? 'var(--text-primary)' : STATUS_COLORS[level];
  const pumpAge = pumpDataTime(pumpStatus);

  return (
    <div
      className="relative flex flex-col items-center justify-center h-full select-none cursor-pointer"
      style={{ overflow: 'hidden' }}
      onClick={onExit}
      title="Click anywhere or press Esc to exit glance mode"
    >
      {/* state-tinted glow; transitions slowly so changes feel calm */}
      <div
        aria-hidden
        className="absolute inset-0 pointer-events-none"
        style={{
          background: `radial-gradient(55% 55% at 50% 38%, color-mix(in srgb, ${stateColor} 13%, transparent), transparent 72%)`,
          transition: 'background 1.5s ease',
        }}
      />

      <button
        onClick={e => { e.stopPropagation(); onExit(); }}
        aria-label="Exit glance mode"
        title="Exit glance mode (Esc)"
        className="glance-exit absolute top-3 right-3 p-2 rounded-md cursor-pointer transition-opacity"
        style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', opacity: hintVisible ? 0.9 : 0.4, zIndex: 2 }}
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M8 3v3a2 2 0 0 1-2 2H3M21 8h-3a2 2 0 0 1-2-2V3M3 16h3a2 2 0 0 1 2 2v3M16 21v-3a2 2 0 0 1 2-2h3" />
        </svg>
      </button>

      {(!connected || alert) && (
        <span className="absolute top-4 left-5" style={{ color: 'var(--status-danger)', fontSize: 'clamp(1rem, 3.5vh, 1.5rem)', zIndex: 1 }}>
          {[!connected && 'Not connected · showing last known values', alert].filter(Boolean).join(' · ')}
        </span>
      )}

      <div className="relative flex items-baseline gap-[2vw]" style={{ zIndex: 1 }}>
        <span
          className="font-bold tabular-nums tracking-tight leading-none glow-text"
          style={{
            color: stateColor,
            fontFamily: 'var(--font-display)',
            fontSize: 'clamp(6rem, 42vh, 18rem)',
            opacity: dim ? 0.8 : 1,
          }}
        >
          {reading ? formatGlucose(reading.value, units) : '---'}
        </span>
        {reading && (
          <span className="leading-none" style={{ color: trendColor, fontSize: 'clamp(3rem, 18vh, 8rem)', opacity: dim ? 0.8 : 1 }}>
            {trend ? trend.arrow : UNKNOWN_ARROW}
          </span>
        )}
      </div>

      {demo && <span className="relative" style={{ zIndex: 1 }}><DemoChip /></span>}
      {zoneLabel && (
        <span className="relative font-semibold tracking-wide" style={{ color: stateColor, fontSize: 'clamp(1rem, 3.5vh, 1.5rem)', zIndex: 1 }}>
          {zoneLabel}
        </span>
      )}

      {dim && reading && (
        <span className="relative mt-1" style={{ color: 'var(--status-warn)', fontSize: 'clamp(1rem, 3.5vh, 1.5rem)', zIndex: 1 }}>
          {getTimeSinceShort(reading.timestamp)}
        </span>
      )}

      {summary && !dim && (
        <span className="relative mt-2 text-center px-6" style={{ color: 'var(--text-secondary)', fontSize: 'clamp(0.9rem, 3vh, 1.4rem)', zIndex: 1 }}>
          {summary}
        </span>
      )}

      <div className="relative flex items-center gap-[3vw] mt-[4vh]" style={{ zIndex: 1, opacity: pumpStale ? 0.6 : 1 }}>
        {iob !== null && (
          <span className="tabular-nums" style={{ color: pumpStale ? 'var(--text-muted)' : AGE_TIER_COLORS[ageTier(iobTime)], fontSize: 'clamp(1.2rem, 5vh, 2.2rem)' }}
            title={iobTime ? `The pump's own IOB, as of ${getTimeSinceShort(iobTime)}` : 'The pump\'s own IOB; report time unknown'}>
            <span style={{ color: 'var(--text-muted)' }}>IOB </span>{iob} U
          </span>
        )}
        {pumpStatus.batteryPercent !== null && (
          <span className="tabular-nums" style={{ color: pumpColor(getBatteryLevel(pumpStatus.batteryPercent)), fontSize: 'clamp(1.2rem, 5vh, 2.2rem)' }}>
            <span style={{ color: 'var(--text-muted)' }}>Pump </span>{pumpStatus.batteryPercent}%
          </span>
        )}
        {pumpStatus.insulinRemaining !== null && (
          <span className="tabular-nums" style={{ color: pumpColor(getInsulinLevel(pumpStatus.insulinRemaining)), fontSize: 'clamp(1.2rem, 5vh, 2.2rem)' }}>
            {Math.round(pumpStatus.insulinRemaining)} U
          </span>
        )}
      </div>
      {pumpAge && (
        <span className="relative mt-1 tabular-nums" style={{ color: pumpStale ? 'var(--status-warn)' : 'var(--text-muted)', fontSize: 'clamp(0.9rem, 2.6vh, 1.2rem)', zIndex: 1 }}>
          Pump data {getTimeSinceShort(pumpAge)}
        </span>
      )}

      {/* exit hint: shown on entry and mouse movement, fades when idle */}
      <span
        aria-hidden
        className="absolute bottom-4 pointer-events-none"
        style={{
          color: 'var(--text-muted)',
          fontSize: '0.85rem',
          opacity: hintVisible ? 0.7 : 0,
          transition: 'opacity 0.6s ease',
          zIndex: 1,
        }}
      >
        Click anywhere or press Esc to exit
      </span>
    </div>
  );
}
