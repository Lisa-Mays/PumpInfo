import { describe, expect, it } from 'vitest';
import { historyDays } from './history';

describe('historyDays', () => {
  it('lists events newest first, grouped by day, with carbs before units', () => {
    const now = new Date(2026, 9, 16, 9, 0);
    const days = historyDays([
      { t: new Date(2026, 9, 15, 20, 0), type: 'food', units: 3, carbs: 30 },
      { t: new Date(2026, 9, 16, 8, 30), type: 'autoCorrection', units: 0.45 },
      { t: new Date(2026, 9, 16, 7, 0), type: 'siteChange' },
    ], now);
    expect(days.map(d => d.title)).toEqual(['Today', 'Yesterday']);
    expect(days[0].rows.map(r => [r.title, r.detail])).toEqual([['Control-IQ correction', '0.45 U'], ['Site change', '']]);
    expect(days[1].rows[0].detail).toBe('30 g · 3 U');
  });

  it('is empty without events', () => {
    expect(historyDays(undefined)).toEqual([]);
  });
});
