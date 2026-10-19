import { describe, expect, it } from 'vitest';
import { formatGlucose, formatGlucoseDelta, toMmol, unitLabel } from './units';

describe('units', () => {
  it('converts the way the phone app does', () => {
    expect(toMmol(180)).toBe(10);
    expect(toMmol(70)).toBe(3.9);
    expect(formatGlucose(142, 'mmol')).toBe('7.9');
    expect(formatGlucose(142, 'mgdl')).toBe('142');
    expect(formatGlucose(100, 'mmol')).toBe('5.6');
  });

  it('signs a change', () => {
    expect(formatGlucoseDelta(5, 'mgdl')).toBe('+5');
    expect(formatGlucoseDelta(-12, 'mgdl')).toBe('-12');
    expect(formatGlucoseDelta(6, 'mmol')).toBe('+0.3');
    expect(formatGlucoseDelta(-1, 'mmol')).toBe('-0.1');
    expect(formatGlucoseDelta(0, 'mmol')).toBe('0.0');
    expect(unitLabel('mmol')).toBe('mmol/L');
  });
});
