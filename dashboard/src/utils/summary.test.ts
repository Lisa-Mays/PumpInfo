import { describe, expect, it, vi, afterEach } from 'vitest';
import type { GlucoseReading } from '../types/glucose';
import type { ComputedTrend } from './trend';
import { describeGlucose } from './summary';

const NOW = Date.UTC(2026, 9, 4, 12, 0, 0);
const reading = (minAgo: number, value: number): GlucoseReading =>
  ({ value, timestamp: new Date(NOW - minAgo * 60000), source: 'dexcom' });
const trend = (level: ComputedTrend['level'], description: string): ComputedTrend =>
  ({ level, description, velocity: level, arrow: '' });

// a climb from 100 to 160 over the last 30 minutes, flat before that
const climb = [60, 55, 50, 45, 40, 35].map(m => reading(m, 100))
  .concat([30, 25, 20, 15, 10, 5, 0].map((m, i) => reading(m, 100 + i * 10)));

afterEach(() => vi.useRealTimers());

describe('describeGlucose', () => {
  it('says nothing about a stale reading or without a trend', () => {
    vi.useFakeTimers({ now: NOW + 20 * 60000 });
    expect(describeGlucose(climb, climb.at(-1)!, trend(2, 'Rising'), null)).toBeNull();
    vi.setSystemTime(NOW);
    expect(describeGlucose(climb, climb.at(-1)!, null, null)).toBeNull();
  });

  it('measures a rise from where it started, in the arrow\'s words', () => {
    vi.useFakeTimers({ now: NOW });
    expect(describeGlucose(climb, climb.at(-1)!, trend(2, 'Rising'), 3))
      .toBe('Rising over the last 30 minutes • +60 mg/dL');
  });

  it('adds IOB only to a fall', () => {
    vi.useFakeTimers({ now: NOW });
    const fall = climb.map(r => ({ ...r, value: 260 - r.value }));
    expect(describeGlucose(fall, fall.at(-1)!, trend(-2, 'Falling'), 1.5))
      .toBe('Falling over the last 30 minutes • -60 mg/dL • 1.5 U IOB');
  });
});

describe('describeGlucose in mmol/L', () => {
  it('states the change in the chosen unit', async () => {
    const { describeGlucose: describe2 } = await import('./summary');
    const { computeTrend } = await import('./trend');
    const t0 = Date.now() - 30 * 60000;
    const history = Array.from({ length: 7 }, (_, i) => ({ value: 100 + i * 12, timestamp: new Date(t0 + i * 5 * 60000), source: 'dexcom' as const }));
    const current = history.at(-1)!;
    const text = describe2(history, current, computeTrend(history, current), null, 'mmol');
    expect(text).toMatch(/mmol\/L/);
    expect(text).not.toMatch(/mg\/dL/);
  });
});
