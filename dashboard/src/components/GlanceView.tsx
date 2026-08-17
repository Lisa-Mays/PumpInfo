import { useEffect, useRef, useState } from 'react';
import type { GlucoseReading, GlucoseRange, PumpStatus } from '../types/glucose';
import { getGlucoseColor, getTrendColor, getTimeSinceShort } from '../utils/glucose';
import { describeGlucose } from '../utils/summary';
import { computeTrend, UNKNOWN_ARROW } from '../utils/trend';
import { useTick } from '../hooks/useTick';

interface Props {
  reading: GlucoseReading | null;
  history: GlucoseReading[];
  iob: number | null;
  pumpStatus: PumpStatus;
  ranges?: GlucoseRange;
  onExit: () => void;
}

const STALE_MS = 12 * 60 * 1000;

/**
 * Glance Mode: the across-the-room layout. Enormous reading + trend, IOB and
 * pump essentials, nothing else. The background carries a soft glow in the
 * current state color — informative at 15 feet, never an alarm.
 */
export function GlanceView({ reading, history, iob, pumpStatus, ranges, onExit }: Props) {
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

  // eslint-disable-next-line react-hooks/purity -- useTick re-renders keep staleness fresh
  const isStale = reading ? Date.now() - reading.timestamp.getTime() > STALE_MS : false;
  const stateColor = !reading ? 'var(--text-muted)'
    : isStale ? 'var(--status-warn)'
    : getGlucoseColor(reading.value, ranges);
  const trend = computeTrend(history, reading);
  const trendColor = !reading || isStale ? stateColor : trend ? getTrendColor(trend.arrow) : 'var(--text-muted)';
  const summary = reading && !isStale ? describeGlucose(history, reading, iob) : null;

  const pumpParts: string[] = [];
  if (pumpStatus.batteryPercent !== null) pumpParts.push(`${pumpStatus.batteryPercent}%`);
  if (pumpStatus.insulinRemaining !== null) pumpParts.push(`${Math.round(pumpStatus.insulinRemaining)} U`);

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
        onClick={onExit}
        aria-label="Exit glance mode"
        title="Exit glance mode (Esc)"
        className="absolute top-3 right-3 p-2 rounded-md cursor-pointer transition-opacity"
        style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', opacity: hintVisible ? 0.9 : 0.4, zIndex: 2 }}
        onMouseEnter={e => { e.currentTarget.style.opacity = '1'; }}
        onMouseLeave={e => { e.currentTarget.style.opacity = hintVisible ? '0.9' : '0.4'; }}
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M8 3v3a2 2 0 0 1-2 2H3M21 8h-3a2 2 0 0 1-2-2V3M3 16h3a2 2 0 0 1 2 2v3M16 21v-3a2 2 0 0 1 2-2h3" />
        </svg>
      </button>

      <div className="relative flex items-baseline gap-[2vw]" style={{ zIndex: 1 }}>
        <span
          className="font-bold tabular-nums tracking-tight leading-none glow-text"
          style={{
            color: stateColor,
            fontFamily: 'var(--font-display)',
            fontSize: 'clamp(6rem, 42vh, 18rem)',
            opacity: isStale ? 0.8 : 1,
          }}
        >
          {reading ? reading.value : '---'}
        </span>
        {reading && (
          <span className="leading-none" style={{ color: trendColor, fontSize: 'clamp(3rem, 18vh, 8rem)', opacity: isStale ? 0.8 : 1 }}>
            {trend ? trend.arrow : UNKNOWN_ARROW}
          </span>
        )}
      </div>

      {isStale && reading && (
        <span className="relative mt-1" style={{ color: 'var(--status-warn)', fontSize: 'clamp(1rem, 3.5vh, 1.5rem)', zIndex: 1 }}>
          {getTimeSinceShort(reading.timestamp)}
        </span>
      )}

      {summary && (
        <span className="relative mt-2 text-center px-6" style={{ color: 'var(--text-secondary)', fontSize: 'clamp(0.9rem, 3vh, 1.4rem)', zIndex: 1 }}>
          {summary}
        </span>
      )}

      <div className="relative flex items-center gap-[3vw] mt-[4vh]" style={{ zIndex: 1 }}>
        {iob !== null && (
          <span className="tabular-nums" style={{ color: 'var(--text-primary)', fontSize: 'clamp(1.2rem, 5vh, 2.2rem)' }}>
            <span style={{ color: 'var(--text-muted)' }}>IOB </span>{iob} U
          </span>
        )}
        {pumpParts.length > 0 && (
          <span className="tabular-nums" style={{ color: 'var(--text-primary)', fontSize: 'clamp(1.2rem, 5vh, 2.2rem)' }}>
            <span style={{ color: 'var(--text-muted)' }}>Pump </span>{pumpParts.join(' • ')}
          </span>
        )}
      </div>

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
