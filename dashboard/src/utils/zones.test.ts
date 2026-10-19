import { describe, expect, it } from 'vitest';
import { zoneRows } from './zones';
import { rangesFor } from './glucose';

describe('zoneRows', () => {
  it('lists the default zones as whole-value ranges', () => {
    expect(zoneRows(rangesFor(), 'mgdl').map(r => [r.title, r.range])).toEqual([
      ['Urgent low', '55 or below'], ['Low', '56–69'], ['In range', '70–180'], ['High', '181–250'], ['Urgent high', 'above 250'],
    ]);
  });

  it('leaves out a zone with no values and converts to mmol/L', () => {
    const rows = zoneRows({ urgentLow: 55, low: 56, high: 250, urgentHigh: 250 }, 'mmol');
    expect(rows.map(r => r.zone)).toEqual(['urgentLow', 'inRange', 'urgentHigh']);
    expect(rows[1].range).toBe('3.1–13.9');
  });
});
