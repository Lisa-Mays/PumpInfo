import { describe, expect, it } from 'vitest';
import type { GlucoseReading } from '../types/glucose';
import { computeTrend, previousReading } from './trend';

const T = Date.UTC(2026, 9, 3, 16, 0, 0);
const series = (values: number[]): GlucoseReading[] =>
  values.map((value, i) => ({ value, timestamp: new Date(T + i * 5 * 60000), source: 'dexcom' }));
const trendOf = (values: number[]) => {
  const h = series(values);
  return computeTrend(h, h.at(-1)!);
};

describe('computeTrend', () => {
  it('shows "?" when there is too little recent history', () => {
    expect(trendOf([120])).toBeNull();
    // the only earlier reading is 20 minutes back
    const h: GlucoseReading[] = [
      { value: 120, timestamp: new Date(T), source: 'dexcom' },
      { value: 130, timestamp: new Date(T + 20 * 60000), source: 'dexcom' },
    ];
    expect(computeTrend(h, h[1])).toBeNull();
  });

  it('reads Dexcom-style rates', () => {
    expect(trendOf([100, 112.5, 125, 137.5, 150])?.description).toBe('Rising');
    expect(trendOf([150, 142, 134, 126])?.description).toBe('Falling slightly');
    expect(trendOf([200, 180, 160, 140])?.description).toBe('Falling quickly');
    expect(trendOf([118, 120, 119, 121, 120, 119, 120, 121])?.description).toBe('Steady');
  });

  it('follows a jump at once instead of the readings before it', () => {
    // falling, then +15 in five minutes
    expect(trendOf([100, 95, 90, 105])?.description).toBe('Rising');
  });

  it('never points against the delta shown next to it', () => {
    // falling, then +5: not "falling slightly"
    expect(trendOf([110, 100, 92, 85, 90])?.level).toBe(0);
    // rising, then -6
    expect(trendOf([90, 102, 114, 126, 120])?.level).toBe(0);
  });

  it('keeps one noisy step from swinging a steady run', () => {
    expect(trendOf([120, 121, 119, 120, 124])?.description).toBe('Steady');
  });

  it('uses the same previous reading as the shown delta', () => {
    const h = series([100, 110]);
    expect(previousReading(h, h[1])).toBe(h[0]);
    expect(computeTrend(h, h[1])?.velocity).toBe(2);
  });

  it("ignores the other feed's copy of the current sample", () => {
    // pump relays falling 2.5 mg/dL/min; Dexcom stalled on its copy of the newest sample
    const pump = series([150, 137.5, 125, 112.5]).map(r => ({ ...r, source: 'pump' as const }));
    const current = pump.at(-1)!;
    const staleDexcom: GlucoseReading = { value: 113, timestamp: new Date(current.timestamp.getTime() - 100_000), source: 'dexcom' };
    const h = [...pump.slice(0, -1), staleDexcom, current];
    expect(previousReading(h, current)).toBe(pump[2]);
    expect(computeTrend(h, current)?.description).toBe('Falling');
  });
});
