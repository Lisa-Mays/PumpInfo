import type { GlucoseReading, GlucoseRange, GlucoseZone } from '../types/glucose';

/** CGMs sample on a 5-minute grid; bucket to it so the same physical sample
 *  seen via Dexcom Share and via the pump's event log collapses to one point.
 *  Exact-ms dedupe can't do this: Dexcom sends UTC-aware timestamps and the
 *  pump sends naive pump-local ones, so they never land on the same value. */
export const SAMPLE_BUCKET_MS = 5 * 60 * 1000;

export function sampleBucket(t: Date): number {
  return Math.round(t.getTime() / SAMPLE_BUCKET_MS);
}

/**
 * Merge readings into a history series, one entry per 5-minute bucket.
 * Dexcom always wins a collision — the pump's copy is a lower-fidelity relay
 * kept only as an outage backup. Result is sorted oldest to newest.
 */
export function mergeReadings(
  base: readonly GlucoseReading[],
  incoming: readonly GlucoseReading[],
): GlucoseReading[] {
  const byBucket = new Map<number, GlucoseReading>();
  for (const r of base) byBucket.set(sampleBucket(r.timestamp), r);
  for (const r of incoming) {
    const key = sampleBucket(r.timestamp);
    const existing = byBucket.get(key);
    if (!existing) {
      byBucket.set(key, r);
      continue;
    }
    // dexcom beats pump; between two of the same source, newest wins
    const beatsExisting =
      existing.source === 'pump' && r.source === 'dexcom'
        ? true
        : existing.source === 'dexcom' && r.source === 'pump'
          ? false
          : r.timestamp.getTime() >= existing.timestamp.getTime();
    if (beatsExisting) byBucket.set(key, r);
  }
  return [...byBucket.values()].sort((a, b) => a.timestamp.getTime() - b.timestamp.getTime());
}

// backend sends epoch ms; string timestamps are a legacy fallback
export function parseTimestamp(ts: string | number | null | undefined): Date {
  if (ts == null) return new Date(NaN);
  if (typeof ts === 'number') return new Date(ts);
  // manual parse with Date.UTC to avoid platform quirks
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

export const DEFAULT_RANGES: GlucoseRange = {
  urgentLow: 55,
  low: 70,
  high: 180,
  urgentHigh: 250,
};

export function getGlucoseZone(value: number, ranges = DEFAULT_RANGES): GlucoseZone {
  if (value <= ranges.urgentLow) return 'urgentLow';
  if (value <= ranges.low) return 'low';
  if (value >= ranges.urgentHigh) return 'urgentHigh';
  if (value >= ranges.high) return 'high';
  return 'inRange';
}

/**
 * Semantic, theme-aware zone colors. Highs are warm amber/orange, lows are
 * red (Dexcom convention) so color alone distinguishes direction out of range.
 */
export function getGlucoseColor(value: number, ranges = DEFAULT_RANGES): string {
  const zone = getGlucoseZone(value, ranges);
  const colors: Record<GlucoseZone, string> = {
    urgentHigh: 'var(--glucose-urgent-high)',
    high: 'var(--glucose-high)',
    inRange: 'var(--glucose-in-range)',
    low: 'var(--glucose-low)',
    urgentLow: 'var(--glucose-urgent-low)',
  };
  return colors[zone];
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

/** pump uploads roughly hourly; flag when uploads have clearly stopped */
export function getUploadLevel(lastUpload: Date): StatusLevel {
  const hrs = (Date.now() - lastUpload.getTime()) / 3600000;
  if (hrs > 6) return 'danger';
  if (hrs > 3) return 'warn';
  return 'ok';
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

/** Returns "Just now" / "1 minute ago" / "2 minutes ago" etc. */
export function getTimeSince(date: Date): string {
  const diff = Date.now() - date.getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return 'Just now';
  if (mins === 1) return '1 minute ago';
  if (mins < 60) return `${mins} minutes ago`;
  const hrs = Math.floor(mins / 60);
  const remainMins = mins % 60;
  if (hrs < 24) {
    return remainMins > 0 ? `${hrs}h ${remainMins}m ago` : `${hrs}h ago`;
  }
  return `${Math.floor(hrs / 24)}d ago`;
}

/** Formats as "Just now · 11:42 PM" or "3 minutes ago · 11:39 PM" */
export function getTimeSinceWithClock(date: Date): { elapsed: string; clock: string; isStale: boolean } {
  const diff = Date.now() - date.getTime();
  const mins = Math.floor(diff / 60000);
  const clock = formatTimestamp(date);
  const isStale = diff > 10 * 60 * 1000; // >10 min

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
  const mins = Math.floor((Date.now() - date.getTime()) / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  const remH = hrs % 24;
  return days < 3 && remH > 0 ? `${days}d ${remH}h ago` : `${days}d ago`;
}

export function calculateAverageBG(readings: GlucoseReading[]): number | null {
  if (readings.length === 0) return null;
  const sum = readings.reduce((acc, r) => acc + r.value, 0);
  return Math.round(sum / readings.length);
}

export function calculateTimeInRange(readings: GlucoseReading[], ranges = DEFAULT_RANGES): number | null {
  if (readings.length === 0) return null;
  const inRange = readings.filter(r => r.value >= ranges.low && r.value <= ranges.high);
  return Math.round((inRange.length / readings.length) * 100);
}