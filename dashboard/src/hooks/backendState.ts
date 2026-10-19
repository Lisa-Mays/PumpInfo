// pure state updates for the backend's websocket messages, kept out of the
// hook so the merge rules can be tested without a socket

import type { GlucoseReading, PumpStatus, BolusEvent, GlucoseSource, ChartEventMarker, ChartEventType } from '../types/glucose';
import { parseTimestamp, mergeReadings, trimHistory, isReadingStale, SAME_SAMPLE_MS } from '../utils/glucose';

export interface BackendData {
  currentReading: GlucoseReading | null;
  glucoseHistory: GlucoseReading[];
  glucoseSource: GlucoseSource;
  pumpStatus: PumpStatus;
  lastBolus: BolusEvent | null;
  iob: number | null;
  dailyCarbs: number | null;
  dexcomConnected: boolean;
  tandemConnected: boolean;
}

const EMPTY_PUMP_STATUS: PumpStatus = {
  batteryPercent: null, insulinRemaining: null, lastChargeTime: null, lastSiteChange: null,
  lastUploadTime: null, activeExtendedBolus: null, dataTime: null,
  iobEstimated: false, insulinEstimated: false,
};

export const INITIAL_DATA: BackendData = {
  currentReading: null,
  glucoseHistory: [],
  glucoseSource: 'dexcom',
  pumpStatus: EMPTY_PUMP_STATUS,
  lastBolus: null,
  iob: null,
  dailyCarbs: null,
  dexcomConnected: false,
  tandemConnected: false,
};

type Raw = Record<string, unknown>;

// pump readings carry tandem's utc time, or the pump's own clock when tandem
// gave none. one dated past this is from a pump clock running ahead of the pc
// (a missed dst change); shown, it would stay "newest" and hold the big number
const PUMP_FUTURE_TOLERANCE_MS = 2 * 60_000;

function num(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null;
}

function date(v: unknown): Date | null {
  if (typeof v !== 'string' && typeof v !== 'number') return null;
  const d = parseTimestamp(v);
  return isNaN(d.getTime()) ? null : d;
}

function oneOf<T extends string>(v: unknown, allowed: readonly T[]): T | undefined {
  return allowed.find(a => a === v);
}

const USER_MODES = ['standard', 'sleep', 'exercise'] as const;
const CONTROL_IQ_STATES = ['on', 'off', 'suspended'] as const;
const CHART_EVENT_TYPES: readonly ChartEventType[] = ['food', 'correction', 'autoCorrection', 'suspend', 'siteChange'];

function rows(v: unknown): Raw[] {
  return Array.isArray(v) ? (v.filter(r => r && typeof r === 'object') as Raw[]) : [];
}

function parseReading(raw: unknown, source: GlucoseSource): GlucoseReading | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Raw;
  const value = num(r.value);
  const timestamp = date(r.timestamp);
  if (value === null || timestamp === null) return null;
  return { value, timestamp, source };
}

function newer(a: GlucoseReading | null | undefined, b: GlucoseReading | null): GlucoseReading | null {
  if (!a) return b;
  if (!b) return a;
  return a.timestamp.getTime() >= b.timestamp.getTime() ? a : b;
}

function parsePumpStatus(raw: Raw): PumpStatus {
  const ext = raw.activeExtendedBolus && typeof raw.activeExtendedBolus === 'object' ? raw.activeExtendedBolus as Raw : null;
  const extTime = ext ? date(ext.shown) ?? date(ext.timestamp) : null;
  return {
    batteryPercent: num(raw.batteryPercent),
    insulinRemaining: num(raw.insulinRemaining),
    lastChargeTime: date(raw.lastChargeTime),
    lastSiteChange: date(raw.lastSiteChange),
    lastUploadTime: date(raw.lastUploadedAt),
    activeExtendedBolus: ext && extTime ? { units: num(ext.units) ?? 0, timestamp: extTime } : null,
    dataTime: date(raw.lastEventUtc) ?? date(raw.lastEventTimestamp),
    latestEventTime: date(raw.latestEventUtc) ?? undefined,
    iobEstimated: raw.iobEstimated === true,
    insulinEstimated: raw.insulinRemainingEstimated === true,
    highThreshold: num(raw.highThreshold) ?? undefined,
    lowThreshold: num(raw.lowThreshold) ?? undefined,
    siteChangeDays: num(raw.siteChangeDays) ?? undefined,
    uploadIntervalMinutes: num(raw.uploadIntervalMinutes) ?? undefined,
    uploadRhythmLearning: raw.uploadRhythmLearning === true || undefined,
    userMode: oneOf(raw.userMode, USER_MODES),
    controlIq: oneOf(raw.controlIq, CONTROL_IQ_STATES),
    cgmSessionStart: date(raw.cgmSessionStart) ?? undefined,
    chartEvents: raw.chartEvents === undefined ? undefined : rows(raw.chartEvents).flatMap(e => {
      const t = date(e.t);
      const type = oneOf(e.type, CHART_EVENT_TYPES);
      const marker: ChartEventMarker | null = t && type ? {
        t, type, units: num(e.units) ?? undefined, carbs: num(e.carbs) ?? undefined,
      } : null;
      return marker ? [marker] : [];
    }),
    basalSeries: raw.basalSeries === undefined ? undefined : rows(raw.basalSeries).flatMap(p => {
      const t = date(p.t);
      const rate = num(p.rate);
      return t && rate !== null ? [{ t, rate }] : [];
    }),
  };
}

function parseBolus(raw: unknown): BolusEvent | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Raw;
  const timestamp = date(r.timestamp);
  const units = num(r.units);
  if (!timestamp || units === null) return null;
  return { units, carbs: num(r.carbs), timestamp };
}

/**
 * A glucose_update from Dexcom. History is merged rather than replaced, so a
 * short or empty history (a refetch that failed upstream) never wipes the
 * chart, and pump backup readings newer than Dexcom's survive. The current
 * reading only moves forward: a Dexcom reading older than a pump relay (Share
 * catching up after an outage, a history refetch) never replaces it. A fresh
 * Dexcom copy of the same sample takes over even when the pump's timestamp is
 * a little later.
 */
export function applyGlucoseUpdate(prev: BackendData, data: Raw, now = Date.now()): BackendData {
  const incoming = parseReading(data.current, 'dexcom');
  const history = rows(data.history)
    .map(r => parseReading(r, 'dexcom'))
    .filter((r): r is GlucoseReading => r !== null);
  if (incoming) history.push(incoming);
  const relay = prev.currentReading?.source === 'pump' ? prev.currentReading : null;
  const current = incoming && relay && !isReadingStale(incoming, now)
    && incoming.timestamp.getTime() >= relay.timestamp.getTime() - SAME_SAMPLE_MS
    ? incoming
    : newer(incoming, prev.currentReading);
  return {
    ...prev,
    currentReading: current,
    glucoseHistory: trimHistory(mergeReadings(prev.glucoseHistory, history), now),
    glucoseSource: current?.source ?? 'dexcom',
    dexcomConnected: true,
  };
}

/**
 * A pump_update. The backend has already projected iob and insulin remaining
 * to now. cgmReadings rides along only when the backend judged Dexcom stale or
 * absent; it is merged in as the backup glucose source.
 */
export function applyPumpUpdate(prev: BackendData, p: Raw, now = Date.now()): BackendData {
  const next: BackendData = {
    ...prev,
    pumpStatus: parsePumpStatus(p),
    lastBolus: parseBolus(p.lastBolus),
    iob: num(p.iob),
    dailyCarbs: num(p.dailyCarbs),
    tandemConnected: true,
  };
  const pumpReadings = rows(p.cgmReadings)
    .map(r => parseReading(r, 'pump'))
    .filter((r): r is GlucoseReading => r !== null && r.timestamp.getTime() <= now + PUMP_FUTURE_TOLERANCE_MS);
  if (pumpReadings.length > 0) {
    next.glucoseHistory = trimHistory(mergeReadings(prev.glucoseHistory, pumpReadings), now);
    next.currentReading = newer(next.glucoseHistory.at(-1), prev.currentReading);
    next.glucoseSource = next.currentReading?.source ?? prev.glucoseSource;
  }
  return next;
}
