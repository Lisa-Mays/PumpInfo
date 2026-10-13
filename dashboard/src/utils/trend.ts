import type { GlucoseReading } from '../types/glucose';
import { SAME_SAMPLE_MS } from './glucose';

/**
 * Trend arrow computed from our own reading history: one pipeline for every
 * source (Dexcom, pump CGM, demo) instead of trusting each source's arrow, so
 * the arrow, the word next to it, and the summary sentence always agree.
 *
 * The rate is mostly the newest step (the same pair of readings the +/- delta
 * beside the arrow comes from), blended with a straight-line fit over the
 * last 15 minutes so one wobble doesn't swing it. Dexcom's boundaries and
 * vocabulary map the rate to an arrow: +/-1, +/-2, +/-3 mg/dL per minute.
 * The arrow never points against a delta that is bigger than sensor noise.
 */

/** sign = direction, magnitude = tier (1 slight, 2 single, 3 double) */
export type TrendLevel = -3 | -2 | -1 | 0 | 1 | 2 | 3;

export interface ComputedTrend {
  level: TrendLevel;
  /** blended rate, mg/dL per minute */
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

const STEP_WEIGHT = 0.75;                 // share of the newest step in the rate
const MAX_STEP_MS = 15 * 60 * 1000;       // a step across a longer gap says little about now
const FIT_WINDOW_MS = 15 * 60 * 1000;     // the fit's look-back, as on Dexcom's own arrow
const MIN_FIT_READINGS = 3;
const MIN_FIT_SPAN_MS = 8 * 60 * 1000;
const NOISE_MG = 3;                       // a step this small is within sensor noise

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

/** readings before `current`, oldest first, leaving out the other feed's copy
 *  of the same sample (a stale Dexcom reading just behind a pump relay) */
function before(history: readonly GlucoseReading[], current: GlucoseReading): GlucoseReading[] {
  const cutoff = current.timestamp.getTime() - SAME_SAMPLE_MS;
  return history.filter(r => r.timestamp.getTime() < cutoff);
}

/** the newest earlier sample: the other half of the shown delta */
export function previousReading(history: readonly GlucoseReading[], current: GlucoseReading): GlucoseReading | null {
  return before(history, current).at(-1) ?? null;
}

/** least-squares slope in mg/dL per minute; null when too few or too bunched */
function fitSlope(rs: readonly GlucoseReading[]): number | null {
  if (rs.length < MIN_FIT_READINGS) return null;
  const times = rs.map(r => r.timestamp.getTime() / 60000);
  if ((times[times.length - 1] - times[0]) * 60000 < MIN_FIT_SPAN_MS) return null;
  const mt = times.reduce((a, b) => a + b, 0) / rs.length;
  const mv = rs.reduce((a, r) => a + r.value, 0) / rs.length;
  let num = 0, den = 0;
  rs.forEach((r, i) => {
    num += (times[i] - mt) * (r.value - mv);
    den += (times[i] - mt) ** 2;
  });
  return den > 0 ? num / den : null;
}

/**
 * Trend for the current reading, or null when there is too little recent data
 * for a rate (render "?" for that).
 */
export function computeTrend(
  history: readonly GlucoseReading[],
  current: GlucoseReading | null,
): ComputedTrend | null {
  if (!current) return null;
  const now = current.timestamp.getTime();

  const earlier = before(history, current);
  const prev = earlier.at(-1);
  if (!prev || now - prev.timestamp.getTime() > MAX_STEP_MS) return null;
  const delta = current.value - prev.value;
  const step = delta / ((now - prev.timestamp.getTime()) / 60000);

  // without a recent previous sample the fit's window is empty too, so the
  // step alone decides whether there is a trend at all
  const fit = fitSlope([...earlier.filter(r => now - r.timestamp.getTime() <= FIT_WINDOW_MS), current]);
  let velocity = fit === null ? step : STEP_WEIGHT * step + (1 - STEP_WEIGHT) * fit;
  // an arrow pointing against the delta printed next to it reads as a bug,
  // whatever the readings before it did
  if (Math.abs(delta) >= NOISE_MG && Math.sign(velocity) === -Math.sign(delta)) {
    velocity = 0;
  }

  const level = levelFor(velocity);
  return {
    level,
    velocity: Math.round(velocity * 100) / 100,
    arrow: ARROWS[level],
    description: DESCRIPTIONS[level],
  };
}
