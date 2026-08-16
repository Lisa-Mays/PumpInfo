import type { GlucoseReading, GlucoseRange, GlucoseZone } from '../types/glucose';

// backend sends epoch ms (numbers) now. new Date(number) is bulletproof.
// still handles strings as fallback for any edge cases.
export function parseTimestamp(ts: string | number | null | undefined): Date {
  if (ts == null) return new Date(NaN);
  if (typeof ts === 'number') return new Date(ts);
  // string fallback — manual parse with Date.UTC to avoid platform quirks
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

export function getGlucoseColor(value: number, ranges = DEFAULT_RANGES): string {
  const zone = getGlucoseZone(value, ranges);
  const colors: Record<GlucoseZone, string> = {
    urgentHigh: '#ef4444',
    high: '#f97316',
    inRange: '#22c55e',
    low: '#f97316',
    urgentLow: '#ef4444',
  };
  return colors[zone];
}

export function getTrendColor(arrow: string): string {
  if (['⇈', '↑', '↗'].includes(arrow)) return '#f97316';
  if (['⇊', '↓', '↘'].includes(arrow)) return '#3b82f6';
  return '#22c55e';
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
  const clock = date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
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