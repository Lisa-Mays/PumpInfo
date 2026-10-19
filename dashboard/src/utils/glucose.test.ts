import { describe, expect, it } from 'vitest';
import type { GlucoseReading, PumpStatus } from '../types/glucose';
import {
  mergeReadings, trimHistory, parseTimestamp, getGlucoseZone, calculateTimeInRange, rangesFor,
  calculateAverageBG, isReadingStale, MIN_STATS_READINGS, DEFAULT_RANGES,
  getUploadLevel, isPumpDataStale, tandemUpdatesMissed, uploadCadenceText, uploadSpreadText,
  pumpDataTime, ageTier, iobReportTime, zoneShares,
} from './glucose';

const EMPTY_PUMP: PumpStatus = {
  batteryPercent: null, insulinRemaining: null, lastChargeTime: null, lastSiteChange: null,
  lastUploadTime: null, activeExtendedBolus: null, dataTime: null, iobEstimated: false, insulinEstimated: false,
};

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

describe('pump upload rhythm', () => {
  const NOW = Date.UTC(2026, 9, 14, 23, 50, 0);
  const minsAgo = (m: number) => new Date(NOW - m * 60000);
  const pumpAt = (m: number, uploadIntervalMinutes?: number): PumpStatus => ({
    batteryPercent: null, insulinRemaining: null, lastChargeTime: null, lastSiteChange: null,
    lastUploadTime: null, activeExtendedBolus: null, dataTime: minsAgo(m),
    iobEstimated: false, insulinEstimated: false, uploadIntervalMinutes,
  });

  it('dates the pump data by the newest event, not the 10-minute iob snapshot', () => {
    const p = { ...pumpAt(12, 5), latestEventTime: minsAgo(3) };
    expect(pumpDataTime(p)?.getTime()).toBe(minsAgo(3).getTime());
    expect(getUploadLevel(pumpDataTime(p)!, 5, NOW)).toBe('ok');   // the snapshot alone: warn at 12 min
    expect(getUploadLevel(pumpAt(12, 5).dataTime!, 5, NOW)).toBe('warn');
    expect(pumpDataTime(pumpAt(12, 5))?.getTime()).toBe(minsAgo(12).getTime());  // older backend
  });

  it('expects 5-minute uploads before a rhythm is learned', () => {
    expect(isPumpDataStale(pumpAt(19), true, NOW)).toBe(false);
    expect(isPumpDataStale(pumpAt(21), true, NOW)).toBe(true);
    expect(getUploadLevel(minsAgo(10), undefined, NOW)).toBe('ok');
    expect(getUploadLevel(minsAgo(11), undefined, NOW)).toBe('warn');
    expect(getUploadLevel(minsAgo(21), undefined, NOW)).toBe('danger');
  });

  it('uses the learned 5-minute rhythm', () => {
    expect(isPumpDataStale(pumpAt(19, 5), true, NOW)).toBe(false);
    expect(isPumpDataStale(pumpAt(21, 5), true, NOW)).toBe(true);
    expect(getUploadLevel(minsAgo(9), 5, NOW)).toBe('ok');
    expect(getUploadLevel(minsAgo(11), 5, NOW)).toBe('warn');
    expect(getUploadLevel(minsAgo(21), 5, NOW)).toBe('danger');
  });

  it('an hourly pump (no sugarmate) is judged by its own rhythm', () => {
    expect(isPumpDataStale(pumpAt(21, 60), true, NOW)).toBe(false);
    expect(isPumpDataStale(pumpAt(89, 60), true, NOW)).toBe(false);
    expect(isPumpDataStale(pumpAt(91, 60), true, NOW)).toBe(true);
    expect(getUploadLevel(minsAgo(59), 60, NOW)).toBe('ok');
    expect(getUploadLevel(minsAgo(121), 60, NOW)).toBe('warn');
    // capped at two hours whatever the backend sends
    expect(isPumpDataStale(pumpAt(179, 500), true, NOW)).toBe(false);
    expect(isPumpDataStale(pumpAt(181, 500), true, NOW)).toBe(true);
  });

  it('flags more than two missed tandem uploads in a row', () => {
    const up = (m: number, uploadIntervalMinutes?: number): PumpStatus =>
      ({ ...pumpAt(m + 2, uploadIntervalMinutes), lastUploadTime: minsAgo(m) });
    expect(tandemUpdatesMissed(up(4), true, NOW)).toBe(false);
    expect(tandemUpdatesMissed(up(17), true, NOW)).toBe(false);
    expect(tandemUpdatesMissed(up(18), true, NOW)).toBe(true);
    expect(tandemUpdatesMissed(up(18, 60), true, NOW)).toBe(false);
    expect(tandemUpdatesMissed(up(181, 60), true, NOW)).toBe(false);
    expect(tandemUpdatesMissed(up(183, 60), true, NOW)).toBe(true);
    // the report time stands in without an upload time
    expect(tandemUpdatesMissed(pumpAt(20), true, NOW)).toBe(true);
    // no tandem, or no pump data yet: nothing to say
    expect(tandemUpdatesMissed(up(30), false, NOW)).toBe(false);
    expect(tandemUpdatesMissed({ ...pumpAt(0), dataTime: null }, true, NOW)).toBe(false);
  });

  it('a lost live link is stale whatever the rhythm', () => {
    expect(isPumpDataStale(pumpAt(1, 5), false, NOW)).toBe(true);
  });

  it('names the spread once learned', () => {
    expect(uploadSpreadText(-42, 41)).toBe(' ±40 s');
    expect(uploadSpreadText(-5, 3)).toBe(' ±10 s');
    expect(uploadSpreadText(-130, 60)).toBe(' ±2 min');
    expect(uploadSpreadText(null, null)).toBe('');
    expect(uploadSpreadText(undefined, 30)).toBe('');
  });

  it('names the rhythm', () => {
    expect(uploadCadenceText(5)).toBe('uploads every ~5 min');
    expect(uploadCadenceText(4.8)).toBe('uploads every ~5 min');
    expect(uploadCadenceText(undefined)).toBe('uploads every ~5 min');
    expect(uploadCadenceText(60)).toBe('uploads about hourly');
    expect(uploadCadenceText(15)).toBe('uploads every ~15 min');
    expect(uploadCadenceText(60, true)).toBe('upload rhythm not learned yet');
  });
});

describe('iob age', () => {
  const now = new Date(2026, 9, 16, 12, 0).getTime();
  const ago = (min: number) => new Date(now - min * 60000);

  it('is green to 10 whole minutes, yellow to 15, red after or unknown', () => {
    expect(ageTier(ago(10.9), now)).toBe('fresh');
    expect(ageTier(ago(11), now)).toBe('aging');
    expect(ageTier(ago(15.9), now)).toBe('aging');
    expect(ageTier(ago(16), now)).toBe('old');
    expect(ageTier(null, now)).toBe('old');
  });

  it('holds an iob of 0 at the pump data age when no bolus came since', () => {
    const pump = { ...EMPTY_PUMP, dataTime: ago(50), latestEventTime: ago(4) };
    expect(iobReportTime(pump, 0, ago(120))?.getTime()).toBe(ago(4).getTime());
    expect(iobReportTime(pump, 0, ago(20))?.getTime()).toBe(ago(50).getTime());
    expect(iobReportTime(pump, 1.2, null)?.getTime()).toBe(ago(50).getTime());
  });
});

describe('zone shares', () => {
  it('needs 3 hours of readings, then splits the day by zone', () => {
    const t = new Date();
    const r = (value: number) => ({ value, timestamp: t, source: 'dexcom' as const });
    expect(zoneShares([r(100)])).toBeNull();
    const day = [...Array(30).fill(0).map(() => r(120)), ...Array(6).fill(0).map(() => r(60))];
    const shares = zoneShares(day)!;
    expect(shares.inRange).toBe(83);
    expect(shares.low).toBe(17);
  });
});
