import type { BasalPoint, ChartEventMarker, GlucoseReading } from '../types/glucose';

/** readings further apart than this are drawn as separate line segments; a
 *  straight line across a sensor or connection gap would show data that doesn't exist */
export const LINE_GAP_MS = 15 * 60 * 1000;

interface GlucoseRow {
  time: number;
  value: number | null;
}

/** readings in time order, with a null row inside every gap longer than LINE_GAP_MS so the line breaks there */
export function glucoseRows(readings: readonly GlucoseReading[]): GlucoseRow[] {
  const rows: GlucoseRow[] = [];
  let prev: number | null = null;
  for (const r of readings) {
    const t = r.timestamp.getTime();
    if (prev !== null && t - prev > LINE_GAP_MS) rows.push({ time: (prev + t) / 2, value: null });
    rows.push({ time: t, value: r.value });
    prev = t;
  }
  return rows;
}

/**
 * Basal steps at their own times from `start` to `end`, the pump's last
 * report (or the chart's edge). Past the last report the delivered rate is
 * unknown, so nothing is drawn there. Fewer than two rows draw no step.
 */
export function basalRows(series: readonly BasalPoint[], start: number, end: number): { time: number; rate: number }[] {
  if (end <= start) return [];
  const rows: { time: number; rate: number }[] = [];
  let inEffect: number | null = null;
  for (const p of series) {
    const t = p.t.getTime();
    if (t <= start) inEffect = p.rate;
    else if (t <= end) rows.push({ time: t, rate: p.rate });
  }
  if (inEffect !== null) rows.unshift({ time: start, rate: inEffect });
  const last = rows.at(-1);
  if (last && last.time < end) rows.push({ time: end, rate: last.rate });
  return rows.length >= 2 ? rows : [];
}

export interface EventSlot {
  time: number;
  markers: ChartEventMarker[];
}

/**
 * Events within `groupMs` of a slot's first event share that slot, drawn at
 * the group's mean time and fanned out around it, so none lands more than
 * about half a group away from its real time.
 */
export function eventSlots(events: readonly ChartEventMarker[], groupMs: number): EventSlot[] {
  const sorted = [...events].sort((a, b) => a.t.getTime() - b.t.getTime());
  const groups: ChartEventMarker[][] = [];
  for (const e of sorted) {
    const group = groups.at(-1);
    if (group && e.t.getTime() - group[0].t.getTime() <= groupMs) group.push(e);
    else groups.push([e]);
  }
  return groups.map(markers => ({
    time: markers.reduce((sum, m) => sum + m.t.getTime(), 0) / markers.length,
    markers,
  }));
}
