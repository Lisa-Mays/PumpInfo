import type { GlucoseReading } from '../types/glucose';
import { computeTrend } from './trend';

/**
 * Plain-language description of what glucose has been doing recently.
 *
 * Deliberately DESCRIPTIVE, never prescriptive: these sentences say what is
 * happening ("Falling over the last 30 min"), never what to do about it.
 * No dosing, no treatment suggestions — that's the pump's and the parents' job.
 *
 * The verb comes from the SAME computed trend that drives the arrow
 * (utils/trend.ts), so the sentence can never contradict the arrow.
 */

const MIN_READINGS = 3;
const STEADY_BAND = 20;        // window max-min within this = steady (mg/dL)
const LOOKBACK_MS = 95 * 60 * 1000;   // scan up to ~1.5h back for steady runs
const STALE_MS = 12 * 60 * 1000;

function fmtDuration(ms: number): string {
  const mins = Math.round(ms / 60000 / 5) * 5; // nearest 5 min
  if (mins < 60) return `${mins} minutes`;
  if (mins < 75) return 'hour';
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m ? `${h}h ${m}m` : `${h} hour${h > 1 ? 's' : ''}`;
}

export function describeGlucose(
  history: GlucoseReading[],
  current: GlucoseReading | null,
  iob: number | null,
): string | null {
  if (!current) return null;
  const now = current.timestamp.getTime();
  if (Date.now() - now > STALE_MS) return null; // stale data describes nothing

  const recent = history
    .filter(r => now - r.timestamp.getTime() <= LOOKBACK_MS && r.timestamp.getTime() <= now)
    .sort((a, b) => a.timestamp.getTime() - b.timestamp.getTime());
  if (recent.length < MIN_READINGS) return null;

  // the arrow's verdict is the sentence's verdict
  const trend = computeTrend(history, current);
  if (!trend) return null; // arrow shows "?", saying anything else would contradict it

  if (trend.level !== 0) {
    // 30-minute change: compare against the reading closest to 30 min ago
    const target = now - 30 * 60 * 1000;
    let ref = recent[0];
    for (const r of recent) {
      if (Math.abs(r.timestamp.getTime() - target) < Math.abs(ref.timestamp.getTime() - target)) ref = r;
    }
    const refAge = now - ref.timestamp.getTime();
    // reference roughly 20-45 min back gives a meaningful 30-min delta
    const delta = refAge >= 20 * 60 * 1000 && refAge <= 45 * 60 * 1000
      ? current.value - ref.value
      : null;
    const deltaText = delta !== null
      ? ` over the last 30 minutes • ${delta > 0 ? '+' : ''}${delta} mg/dL`
      : '';
    if (trend.level > 0) {
      return `${trend.description}${deltaText}`;
    }
    const iobText = iob != null && iob >= 0.5 ? ` • ${iob} U IOB` : '';
    return `${trend.description}${deltaText}${iobText}`;
  }

  // steady: longest recent stretch where readings stay inside a narrow band
  let lo = current.value;
  let hi = current.value;
  let runStart = now;
  let sum = 0;
  let count = 0;
  for (let i = recent.length - 1; i >= 0; i--) {
    const v = recent[i].value;
    const nLo = Math.min(lo, v);
    const nHi = Math.max(hi, v);
    if (nHi - nLo > STEADY_BAND) break;
    lo = nLo; hi = nHi;
    runStart = recent[i].timestamp.getTime();
    sum += v; count++;
  }
  const runMs = now - runStart;
  if (count >= MIN_READINGS && runMs >= 15 * 60 * 1000) {
    const around = Math.round(sum / count / 5) * 5; // friendly rounding
    return `Steady around ${around} for the last ${fmtDuration(runMs)}`;
  }

  return null; // wobbling without a clear story — say nothing rather than guess
}
