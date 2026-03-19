import { useState, useEffect } from 'react';
import type { GlucoseReading } from '../types/glucose';
import { getGlucoseColor, getTrendColor, getTimeSinceWithClock } from '../utils/glucose';
import { useTheme } from '../themes/ThemeContext';

interface Props {
  reading: GlucoseReading | null;
  status: 'connected' | 'connecting' | 'error' | 'disconnected';
}

export function GlucoseDisplay({ reading, status }: Props) {
  const { themeId } = useTheme();
  const [, setTick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setTick(t => t + 1), 15000);
    return () => clearInterval(timer);
  }, []);

  if (status === 'disconnected') {
    return (
      <div className="flex flex-col items-center justify-center">
        <span className="text-5xl" style={{ color: 'var(--text-muted)' }}>---</span>
        <span className="text-[10px]" style={{ color: 'var(--text-muted)' }}>Not connected</span>
      </div>
    );
  }

  if (status === 'connecting') {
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
        <span className="text-[10px]" style={{ color: 'var(--text-muted)' }}>Waiting...</span>
      </div>
    );
  }

  const bgColor = getGlucoseColor(reading.value);
  const trendColor = getTrendColor(reading.trendArrow);
  const { elapsed, clock, isStale } = getTimeSinceWithClock(reading.timestamp);

  // Retro terminal prompt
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
            color: bgColor,
            opacity: isStale ? 0.5 : 1,
            fontFamily: 'var(--font-display)',
            textShadow: themeId !== 'glass' ? `0 0 12px ${bgColor}40` : 'none',
          }}
        >
          {reading.value}
        </span>
        <span
          className="text-4xl leading-none"
          style={{ color: trendColor, textShadow: themeId !== 'glass' ? `0 0 8px ${trendColor}40` : 'none' }}
        >
          {reading.trendArrow}
        </span>
      </div>

      <div className="flex items-center gap-1.5 text-[11px]">
        <span style={{ color: 'var(--text-muted)' }}>mg/dL</span>
        <span style={{ color: 'var(--text-secondary)' }}>{reading.trendDescription}</span>
      </div>

      <span className={`text-[10px] mt-0.5 glow-text`} style={{ color: isStale ? 'var(--glucose-urgent)' : 'var(--text-muted)' }}>
        {isStale && '⚠ '}{elapsed}
      </span>
      <span className="text-[9px]" style={{ color: 'var(--text-muted)', opacity: 0.6 }}>
        {clock}
      </span>
    </div>
  );
}