// ws hook for backend connection. all data logic is in python.

import { useState, useEffect, useRef, useCallback } from 'react';
import type { GlucoseReading, PumpStatus, BolusEvent, DexcomCredentials } from '../types/glucose';
import { parseTimestamp } from '../utils/glucose';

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
  pumpStatus: PumpStatus;
  lastBolus: BolusEvent | null;
  iob: number | null;
  dailyCarbs: number | null;
  connectionStatus: 'connected' | 'connecting' | 'error' | 'disconnected';
  dexcomConnected: boolean;
  tandemConnected: boolean;
  lastError: string | null;
}

function parseReading(raw: Record<string, unknown>): GlucoseReading | null {
  if (!raw) return null;
  return {
    value: raw.value as number,
    mmolL: raw.mmolL as number,
    trend: raw.trend as GlucoseReading['trend'],
    trendArrow: raw.trendArrow as string,
    trendDescription: raw.trendDescription as string,
    timestamp: parseTimestamp(raw.timestamp as string | number),
    isStale: raw.isStale as boolean,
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
  return {
    batteryPercent: (raw.batteryPercent as number) ?? null,
    insulinRemaining: (raw.insulinRemaining as number) ?? null,
    lastChargeTime: raw.lastChargeTime ? parseTimestamp(raw.lastChargeTime as string | number) : null,
    lastSiteChange: raw.lastSiteChange ? parseTimestamp(raw.lastSiteChange as string | number) : null,
    lastUploadTime: raw.lastUploadedAt ? parseTimestamp(raw.lastUploadedAt as string | number) : null,
    activeExtendedBolus,
  };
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

  // poll http for pump data, retries every 5s until it arrives
  const pollPumpData = useCallback(async () => {
    try {
      const resp = await fetch(`${API_URL}/tandem/status`);
      if (!resp.ok) {
        if (pollCancelledRef.current) return;
        pumpRetryRef.current = setTimeout(pollPumpData, PUMP_POLL_INTERVAL);
        return;
      }
      const data = await resp.json();
      if (data.pump) {
        // got pump object, check if it has real data
        const p = data.pump;
        const hasData = p.batteryPercent !== null || p.iob !== null || p.lastBolus !== null || p.insulinRemaining !== null;
        if (hasData) {
          // got actual pump data, stop polling
          tandemConnectedRef.current = true;
          setState(prev => ({
            ...prev,
            pumpStatus: parsePumpStatus(p),
            lastBolus: parseBolus(p.lastBolus),
            iob: p.iob ?? null,
            dailyCarbs: p.dailyCarbs ?? null,
            tandemConnected: true,
          }));
        } else {
          // pump object but all nulls, keep polling
          if (pollCancelledRef.current) return;
          pumpRetryRef.current = setTimeout(pollPumpData, PUMP_POLL_INTERVAL);
        }
      } else {
        // no pump at all, keep polling
        if (pollCancelledRef.current) return;
        pumpRetryRef.current = setTimeout(pollPumpData, PUMP_POLL_INTERVAL);
      }
    } catch {
      // backend not responding, keep trying
      if (pollCancelledRef.current) return;
      pumpRetryRef.current = setTimeout(pollPumpData, PUMP_POLL_INTERVAL);
    }
  }, []);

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

      // If no pump data received via WebSocket within 10 seconds, poll HTTP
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
          setState(prev => ({
            ...prev,
            currentReading: parseReading(data.current) ?? prev.currentReading,
            glucoseHistory: (data.history || [])
              .map((r: Record<string, unknown>) => parseReading(r))
              .filter(Boolean)
              .sort((a: GlucoseReading, b: GlucoseReading) => a.timestamp.getTime() - b.timestamp.getTime()),
            dexcomConnected: true,
          }));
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
          tandemConnectedRef.current = true;
          setState(prev => ({
            ...prev,
            pumpStatus: parsePumpStatus(data),
            lastBolus: parseBolus(data.lastBolus),
            iob: data.iob ?? null,
            dailyCarbs: data.dailyCarbs ?? null,
            tandemConnected: true,
          }));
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
      // Suppress error messages during startup grace period
      if (!isStartupPhase()) {
        setState(prev => ({ ...prev, connectionStatus: 'error', lastError: 'WebSocket error' }));
      }
    };
  }, [pollPumpData, requestHistory]);

  const connectDexcom = useCallback(async (creds: DexcomCredentials) => {
    try {
      const resp = await fetch(`${API_URL}/dexcom/connect`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(creds),
      });
      if (!resp.ok) { const err = await resp.json(); throw new Error(err.detail || 'Connection failed'); }
      setState(prev => ({ ...prev, dexcomConnected: true, lastError: null }));
      return true;
    } catch (err) {
      setState(prev => ({ ...prev, lastError: err instanceof Error ? err.message : 'Connection failed' }));
      return false;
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

  const connectTandem = useCallback(async (email: string, password: string) => {
    try {
      const resp = await fetch(`${API_URL}/tandem/connect`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      });
      if (!resp.ok) { const err = await resp.json(); throw new Error(err.detail || 'Connection failed'); }
      tandemConnectedRef.current = true;
      setState(prev => ({ ...prev, tandemConnected: true }));
      fetch(`${API_URL}/tandem/sync?days=3`, { method: 'POST' }).catch(() => {});
      return true;
    } catch (err) {
      setState(prev => ({ ...prev, lastError: err instanceof Error ? err.message : 'Connection failed' }));
      return false;
    }
  }, []);

  // Delay first WebSocket connection to give backend time to start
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