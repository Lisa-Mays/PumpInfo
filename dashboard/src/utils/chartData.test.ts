import { describe, expect, it } from 'vitest';
import type { BasalPoint, ChartEventMarker, GlucoseReading } from '../types/glucose';
import { basalRows, eventSlots, glucoseRows, LINE_GAP_MS } from './chartData';

const T0 = Date.UTC(2026, 9, 4, 12, 0, 0);
const at = (min: number) => new Date(T0 + min * 60000);
const reading = (min: number, value = 120): GlucoseReading => ({ value, timestamp: at(min), source: 'dexcom' });

describe('glucoseRows', () => {
  it('breaks the line inside a gap longer than the limit', () => {
    const rows = glucoseRows([reading(0), reading(5), reading(60, 150), reading(65)]);
    expect(rows.map(r => r.value)).toEqual([120, 120, null, 150, 120]);
    expect(rows[2].time).toBe(at(32.5).getTime());
  });

  it('keeps a missed reading or two connected', () => {
    const rows = glucoseRows([reading(0), reading(LINE_GAP_MS / 60000)]);
    expect(rows.every(r => r.value !== null)).toBe(true);
  });
});

describe('basalRows', () => {
  const series: BasalPoint[] = [
    { t: at(-30), rate: 0.6 }, { t: at(-10), rate: 0.8 }, { t: at(20), rate: 0 }, { t: at(50), rate: 0.7 },
  ];

  it('starts with the rate in effect at the window start and keeps real change times', () => {
    expect(basalRows(series, T0, at(40).getTime())).toEqual([
      { time: T0, rate: 0.8 }, { time: at(20).getTime(), rate: 0 }, { time: at(40).getTime(), rate: 0 },
    ]);
  });

  it('runs the last rate to the last report and no further', () => {
    const rows = basalRows(series, T0, at(90).getTime());
    expect(rows.slice(-2)).toEqual([{ time: at(50).getTime(), rate: 0.7 }, { time: at(90).getTime(), rate: 0.7 }]);
  });

  it('draws the rate in effect when the pump reported without a change', () => {
    expect(basalRows(series, at(60).getTime(), at(120).getTime())).toEqual([
      { time: at(60).getTime(), rate: 0.7 }, { time: at(120).getTime(), rate: 0.7 },
    ]);
  });

  it('draws nothing when the pump has not reported since the window start', () => {
    expect(basalRows(series, at(60).getTime(), at(55).getTime())).toEqual([]);
  });
});

describe('eventSlots', () => {
  const ev = (min: number, type: ChartEventMarker['type'] = 'food'): ChartEventMarker => ({ t: at(min), type });

  it('groups close events at their mean time and keeps distant ones apart', () => {
    const slots = eventSlots([ev(30, 'suspend'), ev(0), ev(4, 'correction'), ev(12)], 10 * 60000);
    expect(slots.map(s => [s.time, s.markers.map(m => m.type)])).toEqual([
      [at(2).getTime(), ['food', 'correction']],
      [at(12).getTime(), ['food']],
      [at(30).getTime(), ['suspend']],
    ]);
  });

  it('keeps zoomed-in events at their own times', () => {
    const slots = eventSlots([ev(0, 'correction'), ev(9)], 3 * 60 * 60000 / 80);
    expect(slots.map(s => s.time)).toEqual([at(0).getTime(), at(9).getTime()]);
  });
});
