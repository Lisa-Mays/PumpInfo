// what the history screen lists: the pump's log of the last 24 hours, newest
// first, grouped by day, as on the phone

import type { ChartEventMarker, ChartEventType } from '../types/glucose';
import { formatTimestamp } from './glucose';

export const EVENT_TITLES: Record<ChartEventType, string> = {
  food: 'Meal bolus',
  correction: 'Correction bolus',
  autoCorrection: 'Control-IQ correction',
  suspend: 'Insulin suspended',
  siteChange: 'Site change',
};

export interface HistoryRow {
  id: string;
  type: ChartEventType;
  title: string;
  /** "30 g · 3 U", "1.25 U", or "" */
  detail: string;
  time: string;
}

export interface HistoryDay {
  title: string;
  rows: HistoryRow[];
}

function units(u: number): string {
  return `${Number(u.toFixed(2))} U`;
}

function dayTitle(t: Date, now: Date): string {
  const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((start(now) - start(t)) / 86_400_000);
  if (days === 0) return 'Today';
  if (days === 1) return 'Yesterday';
  return t.toLocaleDateString([], { weekday: 'long', month: 'short', day: 'numeric' });
}

export function historyDays(events: readonly ChartEventMarker[] | undefined, now = new Date()): HistoryDay[] {
  const sorted = [...(events ?? [])].sort((a, b) => b.t.getTime() - a.t.getTime());
  const out: HistoryDay[] = [];
  sorted.forEach((e, i) => {
    const detail = [e.carbs ? `${e.carbs} g` : '', e.units != null ? units(e.units) : ''].filter(Boolean).join(' · ');
    const row: HistoryRow = {
      id: `${e.t.getTime()}-${e.type}-${i}`, type: e.type, title: EVENT_TITLES[e.type], detail, time: formatTimestamp(e.t),
    };
    const title = dayTitle(e.t, now);
    const last = out.at(-1);
    if (last && last.title === title) last.rows.push(row);
    else out.push({ title, rows: [row] });
  });
  return out;
}
