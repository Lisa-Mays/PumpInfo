import type { GlucoseReading, GlucoseRange, ConnectionStatus, GlucoseSource } from '../types/glucose';
import { getGlucoseColor, getTrendColor, getTimeSinceWithClock } from '../utils/glucose';
import { useTheme } from '../themes/ThemeContext';
import { useTick } from '../hooks/useTick';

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
}

/** delta vs previous reading, only when the gap looks like one CGM interval */
function getDelta(current: GlucoseReading, previous: GlucoseReading | null | undefined): string | null {
  if (!previous) return null;
  const gapMin = (current.timestamp.getTime() - previous.timestamp.getTime()) / 60000;
  if (gapMin <= 0 || gapMin > 15) return null;
  const d = current.value - previous.value;
  return d > 0 ? `+${d}` : `${d}`;
}

export function GlucoseDisplay({ reading, previousReading, status, ranges, source, summary }: Props) {
  const { themeId } = useTheme();
  useTick(15000); // keep "N minutes ago" fresh

  if (status === 'disconnected') {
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

  const { elapsed, clock, isStale } = getTimeSinceWithClock(reading.timestamp);
  const displayColor = isStale ? STALE_COLOR : getGlucoseColor(reading.value, ranges);
  const trendColor = isStale ? STALE_COLOR : getTrendColor(reading.trendArrow);
  const delta = getDelta(reading, previousReading);
  const showPrompt = themeId === 'retro';

  return (
    <div className="flex flex-col items-center justify-center gap-0.5">
      {showPrompt && (
        <div className="text-[10px] self-start px-2 glow-text" style={{ color: 'var(--text-secondary)' }}>
          {'>'} glucose.read()
        </div>
      )}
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
          {reading.value}
        </span>
        <span
          className="leading-none"
          style={{
            color: trendColor,
            opacity: isStale ? 0.75 : 1,
            fontSize: 'clamp(1.9rem, 7.5vh, 2.5rem)',
          }}
        >
          {reading.trendArrow}
        </span>
      </div>

      <div className="flex items-center gap-2 text-[12px] mt-1">
        <span style={{ color: isStale ? STALE_COLOR : 'var(--text-muted)', opacity: isStale ? 0.75 : 1 }}>mg/dL</span>
        <span style={{ color: isStale ? STALE_COLOR : 'var(--text-secondary)', opacity: isStale ? 0.75 : 1 }}>{reading.trendDescription}</span>
        {delta && !isStale && (
          <span className="tabular-nums font-medium" style={{ color: 'var(--text-secondary)' }} title="Change since previous reading">
            {delta}
          </span>
        )}
      </div>

      <span className="text-[11px] mt-0.5 glow-text" style={{ color: isStale ? STALE_COLOR : 'var(--text-muted)' }} title={clock}>
        {isStale ? `${elapsed} · stale` : elapsed}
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
