// ws hook for backend connection. all data logic is in python.

import { useState, useEffect, useRef, useCallback } from 'react';
import type { GlucoseReading, PumpStatus, BolusEvent, DexcomCredentials, ConnectionStatus, GlucoseSource, ChartEventMarker } from '../types/glucose';
import { parseTimestamp, mergeReadings } from '../utils/glucose';

const WS_URL = 'ws://127.0.0.1:8765/ws';
const API_URL = 'http://127.0.0.1:8765';
const RECONNECT_DELAY = 2000;
const STARTUP_DELAY = 1000;     // brief wait before first WS attempt
const STARTUP_GRACE = 20000;    // suppress errors during this period
const PUMP_POLL_DELAY = 5000;   // start polling for pump data after this
const PUMP_POLL_INTERVAL = 5000; // keep polling every 5s until pump data arrives

interface BackendState {
  currentReading: GlucoseReading | null;
  glucoseHistory: GlucoseReading[];
  glucoseSource: GlucoseSource;
  pumpStatus: PumpStatus;
  lastBolus: BolusEvent | null;
  iob: number | null;
  dailyCarbs: number | null;
  connectionStatus: ConnectionStatus;
  dexcomConnected: boolean;
  tandemConnected: boolean;
  lastError: string | null;
}

function parseReading(raw: Record<string, unknown>): GlucoseReading | null {
  if (!raw) return null;
  const timestamp = parseTimestamp(raw.timestamp as string | number);
  if (isNaN(timestamp.getTime())) return null;
  return {
    value: raw.value as number,
    mmolL: raw.mmolL as number,
    trend: raw.trend as GlucoseReading['trend'],
    trendArrow: raw.trendArrow as string,
    trendDescription: raw.trendDescription as string,
    timestamp,
    isStale: raw.isStale as boolean,
    source: 'dexcom',
  };
}

function parsePumpStatus(raw: Record<string, unknown>): PumpStatus {
  let activeExtendedBolus = null;
  const ext = raw.activeExtendedBolus as Record<string, unknown> | null;
  if (ext) {
    activeExtendedBolus = {
      bolusid: ext.bolusid as number,
      units: ext.units as number,
      timestamp: parseTimestamp(ext.timestamp as string | number),
    };
  }
  const chartEventsRaw = raw.chartEvents as Record<string, unknown>[] | undefined;
  const basalRaw = raw.basalSeries as Record<string, unknown>[] | undefined;
  return {
    batteryPercent: (raw.batteryPercent as number) ?? null,
    insulinRemaining: (raw.insulinRemaining as number) ?? null,
    lastChargeTime: raw.lastChargeTime ? parseTimestamp(raw.lastChargeTime as string | number) : null,
    lastSiteChange: raw.lastSiteChange ? parseTimestamp(raw.lastSiteChange as string | number) : null,
    lastUploadTime: raw.lastUploadedAt ? parseTimestamp(raw.lastUploadedAt as string | number) : null,
    activeExtendedBolus,
    highThreshold: raw.highThreshold != null ? (raw.highThreshold as number) : undefined,
    lowThreshold: raw.lowThreshold != null ? (raw.lowThreshold as number) : undefined,
    siteChangeDays: raw.siteChangeDays != null ? (raw.siteChangeDays as number) : undefined,
    userMode: raw.userMode != null ? (raw.userMode as PumpStatus['userMode']) : undefined,
    controlIq: raw.controlIq != null ? (raw.controlIq as PumpStatus['controlIq']) : undefined,
    currentBasalRate: raw.currentBasalRate != null ? (raw.currentBasalRate as number) : undefined,
    cgmSessionStart: raw.cgmSessionStart ? parseTimestamp(raw.cgmSessionStart as string | number) : undefined,
    chartEvents: chartEventsRaw
      ?.map(e => ({
        t: parseTimestamp(e.t as string | number),
        type: e.type as ChartEventMarker['type'],
        units: e.units != null ? (e.units as number) : undefined,
        carbs: e.carbs != null ? (e.carbs as number) : undefined,
      }))
      .filter(e => !isNaN(e.t.getTime())),
    basalSeries: basalRaw
      ?.map(p => ({ t: parseTimestamp(p.t as string | number), rate: p.rate as number }))
      .filter(p => !isNaN(p.t.getTime())),
  };
}

// pump cgm backup reading ({value, timestamp, rate}) to GlucoseReading.
// timestamps are naive pump-local strings, parseTimestamp treats them as
// local time just like the other pump timestamps.
function parsePumpCgmReading(raw: Record<string, unknown>): GlucoseReading | null {
  if (!raw || raw.value == null) return null;
  const timestamp = parseTimestamp(raw.timestamp as string | number);
  if (isNaN(timestamp.getTime())) return null;
  const value = raw.value as number;
  const rate = (raw.rate as number) ?? 0;
  const trend: GlucoseReading['trend'] = rate > 2 ? 'SingleUp' : rate < -2 ? 'SingleDown' : 'Flat';
  return {
    value,
    mmolL: Math.round(value * 0.0555 * 10) / 10,
    trend,
    trendArrow: trend === 'SingleUp' ? '↑' : trend === 'SingleDown' ? '↓' : '→',
    trendDescription: trend === 'SingleUp' ? 'Rising' : trend === 'SingleDown' ? 'Falling' : 'Steady',
    timestamp,
    isStale: Date.now() - timestamp.getTime() > 600000,
    source: 'pump',
  };
}

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : 'Connection failed';
}

function parseBolus(raw: Record<string, unknown> | null): BolusEvent | null {
  if (!raw || raw.timestamp == null) return null;
  return {
    type: (raw.type as BolusEvent['type']) || 'standard',
    units: raw.units as number,
    carbs: (raw.carbs as number) ?? null,
    timestamp: parseTimestamp(raw.timestamp as string | number),
  };
}

export function useBackend() {
  const [state, setState] = useState<BackendState>({
    currentReading: null,
    glucoseHistory: [],
    glucoseSource: 'dexcom',
    pumpStatus: { batteryPercent: null, insulinRemaining: null, lastChargeTime: null, lastSiteChange: null, lastUploadTime: null, activeExtendedBolus: null },
    lastBolus: null,
    iob: null,
    dailyCarbs: null,
    connectionStatus: 'connecting',  // start as connecting, not disconnected
    dexcomConnected: false,
    tandemConnected: false,
    lastError: null,
  });

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pingTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const pumpPollStartRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pumpRetryRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pollCancelledRef = useRef(false);
  const tandemConnectedRef = useRef(false);
  const startTimeRef = useRef<number>(Date.now());

  const isStartupPhase = () => Date.now() - startTimeRef.current < STARTUP_GRACE;

  // apply a raw pump payload to state (shared by ws pump_update and http poll)
  const applyPumpData = useCallback((p: Record<string, unknown>) => {
    tandemConnectedRef.current = true;
    setState(prev => {
      const next: BackendState = {
        ...prev,
        pumpStatus: parsePumpStatus(p),
        lastBolus: parseBolus((p.lastBolus as Record<string, unknown> | null) ?? null),
        iob: (p.iob as number | null) ?? null,
        dailyCarbs: (p.dailyCarbs as number | null) ?? null,
        tandemConnected: true,
      };
      // cgmReadings only rides the payload when the backend judged dexcom
      // stale or absent; merge it in as the backup glucose source
      const cgmRaw = p.cgmReadings as Record<string, unknown>[] | undefined;
      const pumpReadings = (cgmRaw || [])
        .map(parsePumpCgmReading)
        .filter((r): r is GlucoseReading => r !== null);
      if (pumpReadings.length > 0) {
        // bucket to the 5-min sample grid so a pump relay of a reading dexcom
        // already gave us replaces it instead of plotting alongside it
        next.glucoseHistory = mergeReadings(prev.glucoseHistory, pumpReadings);
        const newest = next.glucoseHistory[next.glucoseHistory.length - 1];
        if (newest && (!prev.currentReading || newest.timestamp.getTime() > prev.currentReading.timestamp.getTime())) {
          next.currentReading = newest;
          next.glucoseSource = newest.source;
        }
      }
      return next;
    });
  }, []);

  // poll http for pump data, retries every 5s until it arrives
  const pollPumpData = useCallback(async () => {
    const scheduleRetry = () => {
      if (pollCancelledRef.current) return;
      pumpRetryRef.current = setTimeout(pollPumpData, PUMP_POLL_INTERVAL);
    };
    try {
      const resp = await fetch(`${API_URL}/tandem/status`);
      if (!resp.ok) {
        scheduleRetry();
        return;
      }
      const data = await resp.json();
      // backend returns an all-null pump object until its first tandem sync
      const p = data.pump;
      const hasData = p && (p.batteryPercent !== null || p.iob !== null || p.lastBolus !== null || p.insulinRemaining !== null);
      if (hasData) {
        applyPumpData(p);
      } else {
        scheduleRetry();
      }
    } catch {
      scheduleRetry();
    }
  }, [applyPumpData]);

  const requestHistory = useCallback(async (hours: number) => {
    try {
      await fetch(`${API_URL}/dexcom/history?hours=${hours}`, { method: 'POST' });
    } catch {
      // backend not reachable, ignore
    }
  }, []);

  const connectWebSocket = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN || wsRef.current?.readyState === WebSocket.CONNECTING) return;
    setState(prev => ({ ...prev, connectionStatus: 'connecting' }));

    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;

    ws.onopen = () => {
      setState(prev => ({ ...prev, connectionStatus: 'connected', lastError: null }));
      pingTimerRef.current = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'ping' }));
      }, 30000);

      // (re)load 24h history on every connect/reconnect
      requestHistory(24);

      // fall back to http polling if pump data never shows up over ws
      pumpPollStartRef.current = setTimeout(() => {
        if (!tandemConnectedRef.current) {
          pollCancelledRef.current = false;
          pollPumpData();
        }
      }, PUMP_POLL_DELAY);
    };

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);

        if (msg.type === 'glucose_update' && msg.data) {
          const data = msg.data;
          setState(prev => {
            const current = parseReading(data.current) ?? prev.currentReading;
            const history: GlucoseReading[] = (data.history || [])
              .map((r: Record<string, unknown>) => parseReading(r))
              .filter((r: GlucoseReading | null): r is GlucoseReading => r !== null);
            return {
              ...prev,
              currentReading: current,
              // the current reading is always part of the series, so the
              // chart's last point and the big number describe one sample
              glucoseHistory: mergeReadings(history, current ? [current] : []),
              glucoseSource: 'dexcom',  // real dexcom data takes back over
              dexcomConnected: true,
            };
          });
        }

        if (msg.type === 'pump_update' && msg.data) {
          const data = msg.data;
          // cancel pump poll, got data via ws
          pollCancelledRef.current = true;
          if (pumpPollStartRef.current) {
            clearTimeout(pumpPollStartRef.current);
            pumpPollStartRef.current = null;
          }
          if (pumpRetryRef.current) {
            clearTimeout(pumpRetryRef.current);
            pumpRetryRef.current = null;
          }
          applyPumpData(data);
        }
      } catch (err) {
        console.error('[WS] Parse error:', err);
      }
    };

    ws.onclose = () => {
      if (pingTimerRef.current) clearInterval(pingTimerRef.current);
      // don't show disconnected during startup, just silently reconnect
      if (!isStartupPhase()) {
        setState(prev => ({ ...prev, connectionStatus: 'disconnected' }));
      }
      reconnectTimerRef.current = setTimeout(connectWebSocket, RECONNECT_DELAY);
    };

    ws.onerror = () => {
      if (!isStartupPhase()) {
        setState(prev => ({ ...prev, connectionStatus: 'error', lastError: 'WebSocket error' }));
      }
    };
  }, [applyPumpData, pollPumpData, requestHistory]);

  const connectDexcom = useCallback(async (creds: DexcomCredentials): Promise<{ ok: boolean; error?: string }> => {
    try {
      const resp = await fetch(`${API_URL}/dexcom/connect`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(creds),
      });
      if (!resp.ok) { const err = await resp.json(); throw new Error(err.detail || 'Connection failed'); }
      setState(prev => ({ ...prev, dexcomConnected: true, lastError: null }));
      return { ok: true };
    } catch (err) {
      setState(prev => ({ ...prev, lastError: errorMessage(err) }));
      return { ok: false, error: errorMessage(err) };
    }
  }, []);

  const disconnectDexcom = useCallback(async () => {
    try {
      await fetch(`${API_URL}/dexcom/disconnect`, { method: 'POST' });
    } catch {
      // backend not reachable, still reset local state
    }
    await fetch(`${API_URL}/credentials`, { method: 'DELETE' }).catch(() => {});
    setState(prev => ({ ...prev, dexcomConnected: false, currentReading: null, glucoseHistory: [] }));
  }, []);

  const connectTandem = useCallback(async (email: string, password: string): Promise<{ ok: boolean; error?: string }> => {
    try {
      const resp = await fetch(`${API_URL}/tandem/connect`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      });
      if (!resp.ok) { const err = await resp.json(); throw new Error(err.detail || 'Connection failed'); }
      tandemConnectedRef.current = true;
      setState(prev => ({ ...prev, tandemConnected: true }));
      fetch(`${API_URL}/tandem/sync?days=3`, { method: 'POST' }).catch(() => {});
      return { ok: true };
    } catch (err) {
      setState(prev => ({ ...prev, lastError: errorMessage(err) }));
      return { ok: false, error: errorMessage(err) };
    }
  }, []);

  useEffect(() => {
    const startupTimer = setTimeout(connectWebSocket, STARTUP_DELAY);
    return () => {
      clearTimeout(startupTimer);
      pollCancelledRef.current = true;
      if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
      if (pingTimerRef.current) clearInterval(pingTimerRef.current);
      if (pumpPollStartRef.current) clearTimeout(pumpPollStartRef.current);
      if (pumpRetryRef.current) clearTimeout(pumpRetryRef.current);
      const ws = wsRef.current;
      if (ws) {
        ws.onclose = null;
        ws.onerror = null;
        ws.onmessage = null;
        ws.onopen = null;
        ws.close();
      }
    };
  }, [connectWebSocket]);

  return {
    ...state,
    connectDexcom, disconnectDexcom,
    connectTandem,
    requestHistory,
  };
}
