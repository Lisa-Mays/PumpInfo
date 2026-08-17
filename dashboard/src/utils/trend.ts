import type { GlucoseReading } from '../types/glucose';

/**
 * Trend arrow computed from our own reading history — one pipeline for every
 * source (Dexcom, pump CGM, demo) instead of trusting each source's arrow,
 * so the arrow, the word next to it, and the summary sentence always agree.
 *
 * Method follows what commercial CGMs and the DIY apps converged on:
 * - velocity in mg/dL/min from 3-reading moving averages at both ends of a
 *   ~15 minute window (xDrip style), so one noisy reading can't flip the arrow
 * - Dexcom's boundaries and vocabulary: +/-1, +/-2, +/-3 mg/dL/min
 * - slight hysteresis: a new level must appear on 2 consecutive readings
 *   before the displayed arrow switches, no flapping at the edges
 * - too little data shows "?" rather than a fake steady arrow
 */

/** sign = direction, magnitude = tier (1 slight, 2 single, 3 double) */
export type TrendLevel = -3 | -2 | -1 | 0 | 1 | 2 | 3;

export interface ComputedTrend {
  level: TrendLevel;
  /** smoothed rate, mg/dL per minute */
  velocity: number;
  arrow: string;
  description: string;
}

export const UNKNOWN_ARROW = '?';
export const UNKNOWN_DESCRIPTION = 'Unable to determine';

const ARROWS: Record<TrendLevel, string> = {
  3: '⇈', 2: '↑', 1: '↗', 0: '→', [-1]: '↘', [-2]: '↓', [-3]: '⇊',
};

const DESCRIPTIONS: Record<TrendLevel, string> = {
  3: 'Rising quickly', 2: 'Rising', 1: 'Rising slightly', 0: 'Steady',
  [-1]: 'Falling slightly', [-2]: 'Falling', [-3]: 'Falling quickly',
};

const SMOOTH_N = 3;                    // readings per moving-average endpoint
const WINDOW_MS = 25 * 60 * 1000;      // how far back the slope may look
const MIN_SPAN_MS = 8 * 60 * 1000;     // averaged endpoints closer than this can't give a stable slope

/** Dexcom boundaries: 1 / 2 / 3 mg/dL per minute */
function levelFor(v: number): TrendLevel {
  if (v > 3) return 3;
  if (v > 2) return 2;
  if (v > 1) return 1;
  if (v < -3) return -3;
  if (v < -2) return -2;
  if (v < -1) return -1;
  return 0;
}

/** mean value and mean timestamp of a run of readings */
function centroid(rs: GlucoseReading[]): { value: number; time: number } {
  let v = 0, t = 0;
  for (const r of rs) { v += r.value; t += r.timestamp.getTime(); }
  return { value: v / rs.length, time: t / rs.length };
}

/** raw smoothed velocity, or null when readings are too sparse */
function rawVelocity(history: GlucoseReading[], current: GlucoseReading): number | null {
  const now = current.timestamp.getTime();
  const recent = history
    .filter(r => now - r.timestamp.getTime() <= WINDOW_MS && r.timestamp.getTime() <= now);
  if (!recent.some(r => r.timestamp.getTime() === now)) recent.push(current);
  recent.sort((a, b) => a.timestamp.getTime() - b.timestamp.getTime());

  // need enough points that the two averaged endpoints don't share readings
  if (recent.length < SMOOTH_N + 2) return null;

  const head = centroid(recent.slice(-SMOOTH_N));               // newest 3
  const tail = centroid(recent.slice(0, SMOOTH_N));             // oldest 3 in window
  const spanMs = head.time - tail.time;
  if (spanMs < MIN_SPAN_MS) return null;

  return (head.value - tail.value) / (spanMs / 60000);
}

// hysteresis state, keyed by reading timestamp so React re-renders and
// multiple callers per reading never advance the streak twice
let lastTs = 0;
let displayed: TrendLevel | null = null;
let candidate: TrendLevel | null = null;
let streak = 0;
let cached: ComputedTrend | null = null;

/**
 * Trend for the current reading, or null when a slope can't be computed
 * (render "?" for that). Safe to call from several components: the result
 * is cached per reading timestamp.
 */
export function computeTrend(
  history: GlucoseReading[],
  current: GlucoseReading | null,
): ComputedTrend | null {
  if (!current) return null;
  const ts = current.timestamp.getTime();
  // Only short-circuit when we already have a computed trend for this reading.
  // At startup the current reading can arrive before history has loaded; if we
  // cached null then, keep retrying so the arrow appears as soon as history
  // fills in instead of waiting for the next new reading.
  if (ts === lastTs && cached !== null) return cached;
  lastTs = ts;

  const velocity = rawVelocity(history, current);
  if (velocity === null) {
    // no slope: reset so the next real slope shows immediately
    displayed = null; candidate = null; streak = 0;
    cached = null;
    return null;
  }

  const raw = levelFor(velocity);
  if (displayed === null) {
    displayed = raw; // first computable slope shows immediately
  } else if (raw !== displayed) {
    if (candidate === raw) streak += 1;
    else { candidate = raw; streak = 1; }
    if (streak >= 2) { displayed = raw; candidate = null; streak = 0; }
  } else {
    candidate = null; streak = 0;
  }

  cached = {
    level: displayed,
    velocity: Math.round(velocity * 100) / 100,
    arrow: ARROWS[displayed],
    description: DESCRIPTIONS[displayed],
  };
  return cached;
}
