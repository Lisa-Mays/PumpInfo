import { describe, expect, it } from 'vitest';
import type { GlucoseReading } from '../types/glucose';
import {
  mergeReadings, trimHistory, parseTimestamp, getGlucoseZone, calculateTimeInRange, rangesFor,
  calculateAverageBG, isReadingStale, MIN_STATS_READINGS, DEFAULT_RANGES,
} from './glucose';

const T = Date.UTC(2026, 9, 3, 16, 0, 0);
const at = (sec: number) => new Date(T + sec * 1000);
const dex = (sec: number, value = 120): GlucoseReading => ({ value, timestamp: at(sec), source: 'dexcom' });
const pump = (sec: number, value = 120): GlucoseReading => ({ value, timestamp: at(sec), source: 'pump' });

describe('mergeReadings', () => {
  it('keeps two distinct readings that sit near a 5-minute boundary', () => {
    const out = mergeReadings([], [dex(151, 110), dex(449, 120)]);
    expect(out.map(r => r.value)).toEqual([110, 120]);
  });

  it('drops a pump copy of a dexcom sample, whichever side of a boundary it lands', () => {
    expect(mergeReadings([dex(149)], [pump(151)])).toEqual([dex(149)]);
    expect(mergeReadings([pump(151)], [dex(149)])).toEqual([dex(149)]);
  });

  it('keeps pump readings with no dexcom reading nearby', () => {
    const out = mergeReadings([dex(0)], [pump(300), pump(600)]);
    expect(out.map(r => r.source)).toEqual(['dexcom', 'pump', 'pump']);
  });

  it('lets an incoming reading replace the same instant from the same source', () => {
    const out = mergeReadings([dex(0, 100)], [dex(0, 104)]);
    expect(out).toEqual([dex(0, 104)]);
  });

  it('sorts oldest to newest', () => {
    const out = mergeReadings([dex(600), dex(0)], [dex(300)]);
    expect(out.map(r => r.timestamp.getTime())).toEqual([at(0), at(300), at(600)].map(d => d.getTime()));
  });
});

describe('trimHistory', () => {
  it('drops readings older than 25 hours', () => {
    const now = T + 30 * 3600 * 1000;
    const out = trimHistory([dex(0), dex(6 * 3600)], now);
    expect(out).toEqual([dex(6 * 3600)]);
  });
});

describe('parseTimestamp', () => {
  it('reads UTC, offset and naive local forms', () => {
    expect(parseTimestamp('2026-10-03T16:00:00Z').getTime()).toBe(T);
    expect(parseTimestamp('2026-10-03T16:00:00+00:00').getTime()).toBe(T);
    expect(parseTimestamp('2026-10-03T12:00:00-04:00').getTime()).toBe(T);
    const local = parseTimestamp('2026-10-03T12:00:00');
    expect([local.getHours(), local.getMinutes()]).toEqual([12, 0]);
  });

  it('marks unparseable input invalid', () => {
    expect(isNaN(parseTimestamp(null).getTime())).toBe(true);
    expect(isNaN(parseTimestamp('soon').getTime())).toBe(true);
  });
});

describe('zones and time in range agree on the boundaries', () => {
  it('counts 70 and 180 as in range in both', () => {
    expect(getGlucoseZone(70)).toBe('inRange');
    expect(getGlucoseZone(180)).toBe('inRange');
    expect(getGlucoseZone(69)).toBe('low');
    expect(getGlucoseZone(181)).toBe('high');
    expect(getGlucoseZone(54)).toBe('urgentLow');
    expect(getGlucoseZone(251)).toBe('urgentHigh');
    // 55 is urgent, as Dexcom alarms there; urgent high starts above 250
    expect(getGlucoseZone(55)).toBe('urgentLow');
    expect(getGlucoseZone(56)).toBe('low');
    expect(getGlucoseZone(250)).toBe('high');
    expect(getGlucoseZone(251)).toBe('urgentHigh');
  });

  it('never calls an in-range value urgent when a pump threshold sits on an urgent limit', () => {
    const ranges = { urgentLow: 55, low: 55, high: 250, urgentHigh: 250 };
    expect(getGlucoseZone(250, ranges)).toBe('inRange');
    expect(getGlucoseZone(251, ranges)).toBe('urgentHigh');
    expect(getGlucoseZone(55, ranges)).toBe('inRange');
    expect(getGlucoseZone(54, ranges)).toBe('urgentLow');
    const readings = Array.from({ length: MIN_STATS_READINGS }, (_, i) => dex(i * 300, i % 2 ? 70 : 180));
    expect(calculateTimeInRange(readings, DEFAULT_RANGES)).toBe(100);
  });

  it('shows no 24h figure from a handful of readings', () => {
    expect(calculateTimeInRange([dex(0, 120)])).toBeNull();
    expect(calculateAverageBG([dex(0, 120)])).toBeNull();
  });
});

describe('isReadingStale', () => {
  it('goes stale after 12 minutes, and a future-dated reading is fresh', () => {
    expect(isReadingStale(dex(0), T + 11 * 60 * 1000)).toBe(false);
    expect(isReadingStale(dex(0), T + 13 * 60 * 1000)).toBe(true);
    expect(isReadingStale(dex(600), T)).toBe(false);
  });
});

describe('pump-profile ranges', () => {
  it('uses sensible pump thresholds and falls back on bad ones', () => {
    expect(rangesFor(80, 200)).toEqual({ low: 80, high: 200, urgentLow: 55, urgentHigh: 250 });
    expect(rangesFor(0, 180)).toEqual({ low: 70, high: 180, urgentLow: 55, urgentHigh: 250 });
    expect(rangesFor(150, 120)).toEqual({ low: 70, high: 180, urgentLow: 55, urgentHigh: 250 });
    expect(rangesFor(undefined, 300)).toEqual({ low: 70, high: 300, urgentLow: 55, urgentHigh: 300 });
  });
});
