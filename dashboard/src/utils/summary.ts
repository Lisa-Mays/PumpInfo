import type { GlucoseReading } from '../types/glucose';
import { isReadingStale } from './glucose';
import type { ComputedTrend } from './trend';
import { formatGlucose, formatGlucoseDelta, unitLabel, type GlucoseUnits } from '../units';

/**
 * Plain-language description of what glucose has been doing recently.
 *
 * Deliberately DESCRIPTIVE, never prescriptive: these sentences say what is
 * happening ("Falling over the last 30 min"), never what to do about it.
 * No dosing, no treatment suggestions — that's the pump's and the parents' job.
 *
 * The caller passes the same computed trend that drives the arrow, so the
 * sentence can never contradict it.
 */

const MIN_READINGS = 3;
const STEADY_BAND = 20;        // window max-min within this = steady (mg/dL)
const LOOKBACK_MS = 95 * 60 * 1000;   // scan up to ~1.5h back for steady runs
const MIN_RUN_MS = 12 * 60 * 1000;   // shorter than this isn't a story worth a number
const MIN_RUN_DELTA = 5;             // mg/dL; below this the move is inside CGM noise
const TURN_TOLERANCE = 4;            // mg/dL wobble allowed without calling it a turn
const RECENT_MOVE_LIMIT = 10;        // mg/dL in 15 min; beyond this nothing is "steady"

function fmtDuration(ms: number): string {
  const mins = Math.round(ms / 60000 / 5) * 5; // nearest 5 min
  if (mins < 60) return `${mins} minutes`;
  if (mins < 75) return 'hour';
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m ? `${h}h ${m}m` : `${h} hour${h > 1 ? 's' : ''}`;
}

/**
 * Walk back from the current reading while glucose keeps moving the trend's way
 * and return the turning point it started from: for a rise, the low it came off;
 * for a fall, the peak. Small counter-moves within TURN_TOLERANCE are sensor
 * noise, not a turn. On a tie the latest reading is the turn, so a flat
 * stretch before the move doesn't count toward its duration.
 */
function findTurn(
  recent: GlucoseReading[],
  current: GlucoseReading,
  dir: number,
): { value: number; time: number } {
  let value = current.value;
  let time = current.timestamp.getTime();
  for (let i = recent.length - 1; i >= 0; i--) {
    const v = recent[i].value;
    const beyondTurn = dir > 0 ? v > value + TURN_TOLERANCE : v < value - TURN_TOLERANCE;
    if (beyondTurn) break;
    if (dir > 0 ? v < value : v > value) {
      value = v;
      time = recent[i].timestamp.getTime();
    }
  }
  return { value, time };
}

export function describeGlucose(
  history: GlucoseReading[],
  current: GlucoseReading | null,
  trend: ComputedTrend | null,
  iob: number | null,
  units: GlucoseUnits = 'mgdl',
): string | null {
  if (!current || isReadingStale(current)) return null;
  // the arrow shows "?" without a trend; saying anything else would contradict it
  if (!trend) return null;
  const now = current.timestamp.getTime();

  const recent = history
    .filter(r => now - r.timestamp.getTime() <= LOOKBACK_MS && r.timestamp.getTime() <= now)
    .sort((a, b) => a.timestamp.getTime() - b.timestamp.getTime());
  if (recent.length < MIN_READINGS) return null;

  if (trend.level !== 0) {
    const dir = Math.sign(trend.level);
    // Measure the move from where it started, not from a fixed 30 minutes ago.
    // A fixed window straddles turning points and produces a number that
    // contradicts the verb ("Rising ... -12 mg/dL"), which is exactly the
    // moment the sentence most needs to be trustworthy.
    const turn = findTurn(recent, current, dir);
    const span = now - turn.time;
    const change = current.value - turn.value;

    let deltaText = '';
    if (span >= MIN_RUN_MS && Math.abs(change) >= MIN_RUN_DELTA && Math.sign(change) === dir) {
      deltaText = ` over the last ${fmtDuration(span)} • ${formatGlucoseDelta(change, units)} ${unitLabel(units)}`;
    }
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
  // A run can sit inside the band while the tail of it climbs or drops hard --
  // the arrow hasn't confirmed the new direction yet, but calling that "steady"
  // over-claims. Stay quiet instead.
  const justMoved = recent.some(r =>
    now - r.timestamp.getTime() <= 15 * 60 * 1000 &&
    Math.abs(current.value - r.value) > RECENT_MOVE_LIMIT);
  if (!justMoved && count >= MIN_READINGS && runMs >= 15 * 60 * 1000) {
    const around = Math.round(sum / count / 5) * 5; // friendly rounding
    return `Steady around ${formatGlucose(around, units)} for the last ${fmtDuration(runMs)}`;
  }

  return null; // wobbling without a clear story — say nothing rather than guess
}
