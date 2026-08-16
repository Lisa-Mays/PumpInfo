import type { GlucoseReading, GlucoseRange, ConnectionStatus, GlucoseSource } from '../types/glucose';
import { getGlucoseColor, getTrendColor, getTimeSinceWithClock } from '../utils/glucose';
import { useTheme } from '../themes/ThemeContext';
import { useTick } from '../hooks/useTick';

const STALE_COLOR = '#a855f7'; // purple for stale data

interface Props {
  reading: GlucoseReading | null;
  status: ConnectionStatus;
  ranges?: GlucoseRange;
  source?: GlucoseSource;
}

export function GlucoseDisplay({ reading, status, ranges, source }: Props) {
  const { themeId } = useTheme();
  useTick(15000); // keep "N minutes ago" fresh

  if (status === 'disconnected') {
    return (
      <div className="flex flex-col items-center justify-center">
        <span className="text-5xl" style={{ color: 'var(--text-muted)' }}>---</span>
        <span className="text-[10px]" style={{ color: 'var(--text-muted)' }}>Not connected</span>
      </div>
    );
  }

  if (status === 'connecting' && !reading) {
    return (
      <div className="flex flex-col items-center justify-center">
        <div className="w-6 h-6 border-2 border-t-transparent rounded-full animate-spin" style={{ borderColor: 'var(--accent)', borderTopColor: 'transparent' }} />
        <span className="text-[10px] mt-2" style={{ color: 'var(--text-secondary)' }}>Connecting...</span>
      </div>
    );
  }

  if (!reading) {
    return (
      <div className="flex flex-col items-center justify-center">
        <span className="text-4xl" style={{ color: 'var(--text-muted)' }}>---</span>
        <span className="text-[10px]" style={{ color: 'var(--text-muted)' }}>Waiting for data...</span>
      </div>
    );
  }

  const { elapsed, clock, isStale } = getTimeSinceWithClock(reading.timestamp);
  const displayColor = isStale ? STALE_COLOR : getGlucoseColor(reading.value, ranges);
  const trendColor = isStale ? STALE_COLOR : getTrendColor(reading.trendArrow);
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
          className="text-6xl font-bold tabular-nums tracking-tight leading-none glow-text"
          style={{
            color: displayColor,
            opacity: isStale ? 0.7 : 1,
            fontFamily: 'var(--font-display)',
            textShadow: themeId !== 'glass' ? `0 0 12px ${displayColor}40` : 'none',
          }}
        >
          {reading.value}
        </span>
        <span
          className="text-4xl leading-none"
          style={{
            color: trendColor,
            opacity: isStale ? 0.7 : 1,
            textShadow: themeId !== 'glass' ? `0 0 8px ${trendColor}40` : 'none',
          }}
        >
          {reading.trendArrow}
        </span>
      </div>

      <div className="flex items-center gap-1.5 text-[11px]">
        <span style={{ color: isStale ? STALE_COLOR : 'var(--text-muted)', opacity: isStale ? 0.7 : 1 }}>mg/dL</span>
        <span style={{ color: isStale ? STALE_COLOR : 'var(--text-secondary)', opacity: isStale ? 0.7 : 1 }}>{reading.trendDescription}</span>
      </div>

      <span className="text-[10px] mt-0.5 glow-text" style={{ color: isStale ? STALE_COLOR : 'var(--text-muted)' }}>
        {elapsed}
      </span>
      <span className="text-[9px]" style={{ color: isStale ? STALE_COLOR : 'var(--text-muted)', opacity: isStale ? 0.8 : 0.6 }}>
        {clock}
      </span>
      {source === 'pump' && (
        <span className="text-[9px]" style={{ color: 'var(--text-muted)', opacity: 0.6 }}>
          via pump
        </span>
      )}
    </div>
  );
}