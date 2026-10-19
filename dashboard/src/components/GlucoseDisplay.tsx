import type { GlucoseReading, GlucoseRange, ConnectionStatus, GlucoseSource } from '../types/glucose';
import { getGlucoseColor, getTrendColor, getTimeSinceWithClock } from '../utils/glucose';
import { UNKNOWN_ARROW, UNKNOWN_DESCRIPTION, type ComputedTrend } from '../utils/trend';
import { useTheme } from '../themes/ThemeContext';
import { useTick } from '../hooks/useTick';
import { formatGlucose, formatGlucoseDelta, unitLabel, type GlucoseUnits } from '../units';
import { DemoChip } from './ui';

const STALE_COLOR = 'var(--status-warn)'; // old data is a warning state

interface Props {
  reading: GlucoseReading | null;
  /** reading immediately before the current one, for the delta readout */
  previousReading?: GlucoseReading | null;
  status: ConnectionStatus;
  ranges?: GlucoseRange;
  source?: GlucoseSource;
  /** plain-language "what's happening" line (descriptive only) */
  summary?: string | null;
  /** trend computed from our own history (utils/trend.ts); null = can't compute */
  trend?: ComputedTrend | null;
  units?: GlucoseUnits;
  demo?: boolean;
}

/** delta vs previous reading, only when the gap looks like one CGM interval */
function getDelta(current: GlucoseReading, previous: GlucoseReading | null | undefined, units: GlucoseUnits): string | null {
  if (!previous) return null;
  const gapMin = (current.timestamp.getTime() - previous.timestamp.getTime()) / 60000;
  if (gapMin <= 0 || gapMin > 15) return null;
  return formatGlucoseDelta(current.value - previous.value, units);
}

export function GlucoseDisplay({ reading, previousReading, status, ranges, source, summary, trend, units = 'mgdl', demo = false }: Props) {
  const { themeId } = useTheme();
  useTick(15000); // keep "N minutes ago" fresh

  const offline = status === 'disconnected' || status === 'error';
  if (offline && !reading) {
    return (
      <div className="flex flex-col items-center justify-center">
        <span className="text-5xl" style={{ color: 'var(--text-muted)' }}>---</span>
        <span className="text-[11px] mt-1" style={{ color: 'var(--text-muted)' }}>Not connected</span>
      </div>
    );
  }

  if (status === 'connecting' && !reading) {
    return (
      <div className="flex flex-col items-center justify-center">
        <div className="w-6 h-6 border-2 border-t-transparent rounded-full animate-spin" style={{ borderColor: 'var(--accent)', borderTopColor: 'transparent' }} />
        <span className="text-[11px] mt-2" style={{ color: 'var(--text-secondary)' }}>Connecting...</span>
      </div>
    );
  }

  if (!reading) {
    return (
      <div className="flex flex-col items-center justify-center">
        <span className="text-4xl" style={{ color: 'var(--text-muted)' }}>---</span>
        <span className="text-[11px] mt-1" style={{ color: 'var(--text-muted)' }}>Waiting for data...</span>
      </div>
    );
  }

  // with the link down the last reading stays on screen, marked as not live,
  // rather than flipping to "---" and back on every reconnect attempt
  const { elapsed, clock, isStale: readingStale } = getTimeSinceWithClock(reading.timestamp);
  const notLive = status !== 'connected';
  const isStale = readingStale || notLive;
  const displayColor = isStale ? STALE_COLOR : getGlucoseColor(reading.value, ranges);
  const trendArrow = trend ? trend.arrow : UNKNOWN_ARROW;
  const trendDescription = trend ? trend.description : UNKNOWN_DESCRIPTION;
  const trendColor = isStale ? STALE_COLOR : trend ? getTrendColor(trendArrow) : 'var(--text-muted)';
  const delta = getDelta(reading, previousReading, units);
  const showPrompt = themeId === 'retro';

  return (
    <div className="flex flex-col items-center justify-center gap-0.5">
      {showPrompt && (
        <div className="text-[10px] self-start px-2 glow-text" style={{ color: 'var(--text-secondary)' }}>
          {'>'} glucose.read()
        </div>
      )}
      {demo && <DemoChip />}
      <div className="flex items-baseline gap-2">
        <span
          className="font-bold tabular-nums tracking-tight leading-none glow-text"
          style={{
            color: displayColor,
            opacity: isStale ? 0.75 : 1,
            fontFamily: 'var(--font-display)',
            fontSize: 'clamp(3.25rem, 13vh, 4.5rem)',
          }}
        >
          {formatGlucose(reading.value, units)}
        </span>
        <span
          className="leading-none"
          style={{
            color: trendColor,
            opacity: isStale ? 0.75 : 1,
            fontSize: 'clamp(1.9rem, 7.5vh, 2.5rem)',
          }}
        >
          {trendArrow}
        </span>
      </div>

      <div className="flex items-center gap-2 text-[12px] mt-1">
        <span style={{ color: isStale ? STALE_COLOR : 'var(--text-muted)', opacity: isStale ? 0.75 : 1 }}>{unitLabel(units)}</span>
        <span style={{ color: isStale ? STALE_COLOR : 'var(--text-secondary)', opacity: isStale ? 0.75 : 1 }}>{trendDescription}</span>
        {delta && !isStale && (
          <span className="tabular-nums font-medium" style={{ color: 'var(--text-secondary)' }} title="Change since previous reading">
            {delta}
          </span>
        )}
      </div>

      <span className="text-[11px] mt-0.5 glow-text" style={{ color: isStale ? STALE_COLOR : 'var(--text-muted)' }} title={clock}>
        {notLive ? `${elapsed} · not connected` : isStale ? `${elapsed} · stale` : elapsed}
      </span>
      {summary && !isStale && (
        <span className="text-[11px] mt-2 text-center px-3 leading-snug" style={{ color: 'var(--text-secondary)' }}>
          {summary}
        </span>
      )}
      {source === 'pump' && (
        <span className="text-[10px]" style={{ color: 'var(--text-muted)', opacity: 0.7 }}>
          via pump
        </span>
      )}
    </div>
  );
}
