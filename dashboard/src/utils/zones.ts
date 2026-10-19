import type { GlucoseRange, GlucoseZone } from '../types/glucose';
import { formatGlucose, type GlucoseUnits } from '../units';

interface ZoneRow { zone: GlucoseZone; title: string; range: string; color: string }

/** the zones as ranges of whole values, the same rule getGlucoseZone colours by;
 *  a zone with no values (the pump's high on the urgent-high line) is left out */
export function zoneRows(r: GlucoseRange, units: GlucoseUnits): ZoneRow[] {
  const f = (v: number) => formatGlucose(v, units);
  const urgentLowTop = Math.min(r.urgentLow, r.low - 1);
  const rows: ZoneRow[] = [
    { zone: 'urgentLow', title: 'Urgent low', range: `${f(urgentLowTop)} or below`, color: 'var(--glucose-urgent-low)' },
  ];
  if (urgentLowTop + 1 <= r.low - 1) {
    rows.push({ zone: 'low', title: 'Low', range: `${f(urgentLowTop + 1)}–${f(r.low - 1)}`, color: 'var(--glucose-low)' });
  }
  rows.push({ zone: 'inRange', title: 'In range', range: `${f(r.low)}–${f(r.high)}`, color: 'var(--glucose-in-range)' });
  if (r.high + 1 <= r.urgentHigh) {
    rows.push({ zone: 'high', title: 'High', range: `${f(r.high + 1)}–${f(r.urgentHigh)}`, color: 'var(--glucose-high)' });
  }
  rows.push({ zone: 'urgentHigh', title: 'Urgent high', range: `above ${f(r.urgentHigh)}`, color: 'var(--glucose-urgent-high)' });
  return rows;
}

