import type { GlucoseReading, GlucoseRange, GlucoseZone, PumpStatus } from '../types/glucose';
import {
  HISTORY_KEEP_MS, STALE_READING_MS, expectedUploadIntervalMin, pumpDataStaleMs, tandemMissedAfterMs, uploadOverdueMs,
} from '../config';

/** Dexcom Share and the pump relay the same physical CGM sample with slightly
 *  different timestamps, so a pump reading this close to a Dexcom one is the
 *  same sample. */
export const SAME_SAMPLE_MS = 150 * 1000;

function hasNear(sortedTimes: number[], t: number): boolean {
  let lo = 0;
  let hi = sortedTimes.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const d = sortedTimes[mid] - t;
    if (Math.abs(d) <= SAME_SAMPLE_MS) return true;
    if (d < 0) lo = mid + 1; else hi = mid - 1;
  }
  return false;
}

/**
 * Merge readings into one history series, sorted oldest to newest.
 * Within a source, a reading at the exact same instant is the same sample and
 * the incoming copy wins. Across sources Dexcom wins: a pump reading within
 * SAME_SAMPLE_MS of a Dexcom reading is dropped (the pump's copy is a backup
 * for outages). Distinct readings are never merged, however close.
 */
export function mergeReadings(
  base: readonly GlucoseReading[],
  incoming: readonly GlucoseReading[],
): GlucoseReading[] {
  const byInstant = new Map<string, GlucoseReading>();
  for (const r of base) byInstant.set(`${r.source}:${r.timestamp.getTime()}`, r);
  for (const r of incoming) byInstant.set(`${r.source}:${r.timestamp.getTime()}`, r);
  const all = [...byInstant.values()].sort((a, b) => a.timestamp.getTime() - b.timestamp.getTime());
  const dexcomTimes = all.filter(r => r.source === 'dexcom').map(r => r.timestamp.getTime());
  return all.filter(r => r.source === 'dexcom' || !hasNear(dexcomTimes, r.timestamp.getTime()));
}

/** drop readings older than the stats window plus a margin */
export function trimHistory(readings: GlucoseReading[], now = Date.now()): GlucoseReading[] {
  const cutoff = now - HISTORY_KEEP_MS;
  return readings[0] && readings[0].timestamp.getTime() < cutoff
    ? readings.filter(r => r.timestamp.getTime() >= cutoff)
    : readings;
}

/**
 * Backend timestamps are ISO strings in three forms: UTC with Z or +00:00
 * (Dexcom), another explicit offset, or naive pump-local time (Tandem), which
 * is read as local time on this PC. Parsed by hand so all three behave the
 * same in every webview.
 */
export function parseTimestamp(ts: string | number | null | undefined): Date {
  if (ts == null) return new Date(NaN);
  if (typeof ts === 'number') return new Date(ts);
  const m = ts.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})/);
  if (!m) return new Date(ts);
  const [, y, mo, d, h, mi, s] = m.map(Number);
  if (ts.endsWith('Z') || ts.includes('+00:00')) {
    return new Date(Date.UTC(y, mo - 1, d, h, mi, s));
  }
  const off = ts.match(/([+-])(\d{2}):(\d{2})$/);
  if (off) {
    const sign = off[1] === '+' ? 1 : -1;
    const offMs = sign * (Number(off[2]) * 60 + Number(off[3])) * 60000;
    return new Date(Date.UTC(y, mo - 1, d, h, mi, s) - offMs);
  }
  return new Date(y, mo - 1, d, h, mi, s);
}

/** a reading dated ahead of this PC's clock (pump clock skew) counts as just taken */
function readingAgeMs(reading: GlucoseReading, now = Date.now()): number {
  return Math.max(0, now - reading.timestamp.getTime());
}

export function isReadingStale(reading: GlucoseReading, now = Date.now()): boolean {
  return readingAgeMs(reading, now) > STALE_READING_MS;
}

export const DEFAULT_RANGES: GlucoseRange = {
  urgentLow: 55,
  low: 70,
  high: 180,
  urgentHigh: 250,
};

// pump-profile thresholds outside this are taken as bad data, not a setting
const PLAUSIBLE_MGDL = { min: 40, max: 400 };

function plausible(v: number | undefined): number | undefined {
  return v !== undefined && v >= PLAUSIBLE_MGDL.min && v <= PLAUSIBLE_MGDL.max ? v : undefined;
}

/**
 * The pump profile's low/high thresholds when it reports sensible ones, else
 * the defaults. The urgent bands stay outside them, so an in-range value is
 * never "urgent".
 */
export function rangesFor(lowThreshold?: number, highThreshold?: number): GlucoseRange {
  let low = plausible(lowThreshold) ?? DEFAULT_RANGES.low;
  let high = plausible(highThreshold) ?? DEFAULT_RANGES.high;
  if (low >= high) ({ low, high } = DEFAULT_RANGES);
  return {
    low, high,
    urgentLow: Math.min(DEFAULT_RANGES.urgentLow, low),
    urgentHigh: Math.max(DEFAULT_RANGES.urgentHigh, high),
  };
}

/** low <= value <= high is in range, the same rule time-in-range counts by.
 *  urgent low includes 55 (where Dexcom's urgent-low alarm sounds); urgent
 *  high starts above 250, the consensus "very high" band */
export function getGlucoseZone(value: number, ranges = DEFAULT_RANGES): GlucoseZone {
  if (value >= ranges.low && value <= ranges.high) return 'inRange';
  if (value <= ranges.urgentLow) return 'urgentLow';
  if (value < ranges.low) return 'low';
  if (value > ranges.urgentHigh) return 'urgentHigh';
  return 'high';
}

/** highs warm amber/orange, lows red (the Dexcom convention), from the theme */
const ZONE_COLORS: Record<GlucoseZone, string> = {
  urgentHigh: 'var(--glucose-urgent-high)',
  high: 'var(--glucose-high)',
  inRange: 'var(--glucose-in-range)',
  low: 'var(--glucose-low)',
  urgentLow: 'var(--glucose-urgent-low)',
};

export function getGlucoseColor(value: number, ranges = DEFAULT_RANGES): string {
  return ZONE_COLORS[getGlucoseZone(value, ranges)];
}

export function getTrendColor(arrow: string): string {
  if (['⇈', '↑', '↗'].includes(arrow)) return 'var(--trend-rising)';
  if (['⇊', '↓', '↘'].includes(arrow)) return 'var(--trend-falling)';
  return 'var(--trend-steady)';
}

/** urgency tier for device/status values; drives calm→amber→red styling */
export type StatusLevel = 'ok' | 'warn' | 'danger';

export const STATUS_COLORS: Record<StatusLevel, string> = {
  ok: 'var(--status-ok)',
  warn: 'var(--status-warn)',
  danger: 'var(--status-danger)',
};

export function getBatteryLevel(percent: number): StatusLevel {
  if (percent <= 10) return 'danger';
  if (percent <= 20) return 'warn';
  return 'ok';
}

export function getInsulinLevel(units: number): StatusLevel {
  if (units <= 10) return 'danger';
  if (units <= 20) return 'warn';
  return 'ok';
}

/** flag when the pump's data shows uploads have stopped, judged against the
 *  5-minute upload interval (or the learned one, when close to it) */
export function getUploadLevel(dataTime: Date, intervalMin?: number, now = Date.now()): StatusLevel {
  const age = now - dataTime.getTime();
  const limits = uploadOverdueMs(intervalMin);
  if (age > limits.danger) return 'danger';
  if (age > limits.warn) return 'warn';
  return 'ok';
}

/** " ±40 s" / " ±2 min" from how early and late uploads land (seconds), or "" before it is learned */
export function uploadSpreadText(earlyS?: number | null, lateS?: number | null): string {
  if (earlyS == null || lateS == null) return '';
  const s = Math.max(Math.abs(earlyS), Math.abs(lateS));
  if (s >= 90) return ` ±${Math.round(s / 60)} min`;
  return ` ±${Math.max(10, Math.round(s / 10) * 10)} s`;
}

/** "uploads every ~5 min", or "uploads about hourly": the interval the pump limits are judged by */
export function uploadCadenceText(intervalMin?: number, learning = false): string {
  if (learning) return 'upload rhythm not learned yet';
  const i = expectedUploadIntervalMin(intervalMin);
  return i >= 45 ? 'uploads about hourly' : `uploads every ~${Math.round(i)} min`;
}

export function formatTimestamp(date: Date): string {
  return date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
}

export function formatTimestampFull(date: Date): string {
  const m = date.getMonth() + 1;
  const d = date.getDate();
  const h = date.getHours();
  const min = date.getMinutes().toString().padStart(2, '0');
  const ampm = h >= 12 ? 'PM' : 'AM';
  const h12 = h % 12 || 12;
  return `${m}/${d} ${h12}:${min} ${ampm}`;
}

/** Formats as "Just now · 11:42 PM" or "3 minutes ago · 11:39 PM" */
export function getTimeSinceWithClock(date: Date): { elapsed: string; clock: string; isStale: boolean } {
  const diff = Math.max(0, Date.now() - date.getTime());
  const mins = Math.floor(diff / 60000);
  const clock = formatTimestamp(date);
  const isStale = diff > STALE_READING_MS;

  let elapsed: string;
  if (mins < 1) elapsed = 'Just now';
  else if (mins === 1) elapsed = '1 minute ago';
  else if (mins < 60) elapsed = `${mins} minutes ago`;
  else {
    const hrs = Math.floor(mins / 60);
    const rem = mins % 60;
    elapsed = rem > 0 ? `${hrs}h ${rem}m ago` : `${hrs}h ago`;
  }

  return { elapsed, clock, isStale };
}

/** compact relative time for status rows: "26m ago", "3h ago", "2d ago" */
export function getTimeSinceShort(date: Date): string {
  const mins = Math.floor(Math.max(0, Date.now() - date.getTime()) / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  const remH = hrs % 24;
  return days < 3 && remH > 0 ? `${days}d ${remH}h ago` : `${days}d ago`;
}

/** fewer readings than this (3 hours at 5-minute sampling) can't stand for a 24h figure */
export const MIN_STATS_READINGS = 36;

export function calculateAverageBG(readings: GlucoseReading[]): number | null {
  if (readings.length < MIN_STATS_READINGS) return null;
  const sum = readings.reduce((acc, r) => acc + r.value, 0);
  return Math.round(sum / readings.length);
}

export function calculateTimeInRange(readings: GlucoseReading[], ranges = DEFAULT_RANGES): number | null {
  if (readings.length < MIN_STATS_READINGS) return null;
  const inRange = readings.filter(r => r.value >= ranges.low && r.value <= ranges.high);
  return Math.round((inRange.length / readings.length) * 100);
}

/** how current the pump feed is, for its age, colour and dimming: the newest
 *  event of any type, else the newest iob snapshot (only every 10 min, so it
 *  read 10-16 min old between snapshots), else the last upload */
export function pumpDataTime(pump: PumpStatus): Date | null {
  return pump.latestEventTime ?? pump.dataTime ?? pump.lastUploadTime;
}

/** pump values are shown as last known (dimmed) when old or when the live link is down */
export function isPumpDataStale(pump: PumpStatus, connected: boolean, now = Date.now()): boolean {
  const t = pumpDataTime(pump);
  return !connected || (t !== null && now - t.getTime() > pumpDataStaleMs(pump.uploadIntervalMinutes));
}

/** tandem has missed more than two uploads in a row: no new upload (or,
 *  without an upload time, report) for tandemMissedAfterMs, 17 min at
 *  5-minute uploads. covers checks that fail and checks that find nothing new */
export function tandemUpdatesMissed(pump: PumpStatus, tandemConnected: boolean, now = Date.now()): boolean {
  if (!tandemConnected) return false;
  const t = pump.lastUploadTime ?? pump.dataTime;
  return t !== null && now - t.getTime() > tandemMissedAfterMs(pump.uploadIntervalMinutes);
}

/** how old a value's report is, as a colour: green, yellow, red */
export type AgeTier = 'fresh' | 'aging' | 'old';

/** up to this many whole minutes a value is fresh (green), then aging (yellow) to the next, then old (red) */
export const AGE_FRESH_MAX_MIN = 10;
export const AGE_AGING_MAX_MIN = 15;

export const AGE_TIER_COLORS: Record<AgeTier, string> = {
  fresh: 'var(--status-ok)',
  aging: 'var(--status-warn)',
  old: 'var(--status-danger)',
};

/** judged on the same whole minutes the screen prints: "10m ago" is still
 *  green, "11m ago" yellow, "16m ago" red. no time at all is old, so an age
 *  that can't be shown is never presented as current */
export function ageTier(at: Date | null | undefined, now = Date.now()): AgeTier {
  if (!at) return 'old';
  const minutes = Math.floor(Math.max(0, now - at.getTime()) / 60000);
  if (minutes <= AGE_FRESH_MAX_MIN) return 'fresh';
  if (minutes <= AGE_AGING_MAX_MIN) return 'aging';
  return 'old';
}

/** when the pump reported the iob on screen. the pump reports iob every 10
 *  minutes while it is above 0 but only hourly at 0, and again as soon as it
 *  rises, so an iob of 0 with no bolus since counts as current while the
 *  pump data is: its age is the pump data's */
export function iobReportTime(pump: PumpStatus, iob: number | null, lastBolusAt: Date | null): Date | null {
  const heldAtZero = iob === 0 && pump.dataTime != null
    && (lastBolusAt == null || lastBolusAt.getTime() <= pump.dataTime.getTime());
  return heldAtZero ? pumpDataTime(pump) ?? pump.dataTime : pump.dataTime;
}

/** share of readings in each zone, whole percent; null below MIN_STATS_READINGS */
export function zoneShares(readings: GlucoseReading[], ranges = DEFAULT_RANGES): Record<GlucoseZone, number> | null {
  if (readings.length < MIN_STATS_READINGS) return null;
  const counts: Record<GlucoseZone, number> = { urgentLow: 0, low: 0, inRange: 0, high: 0, urgentHigh: 0 };
  for (const r of readings) counts[getGlucoseZone(r.value, ranges)]++;
  const out = { ...counts };
  for (const z of Object.keys(out) as GlucoseZone[]) out[z] = Math.round((counts[z] / readings.length) * 100);
  return out;
}

/** hours of the last 24 that have at least one reading */
export function coverageHours(readings: GlucoseReading[], now = Date.now()): number {
  const hours = new Set<number>();
  for (const r of readings) {
    const age = now - r.timestamp.getTime();
    if (age >= 0 && age < 24 * 3600_000) hours.add(Math.floor(age / 3600_000));
  }
  return hours.size;
}
