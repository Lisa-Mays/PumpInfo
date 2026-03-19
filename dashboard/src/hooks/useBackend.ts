/**
 * React hook to connect to the Python FastAPI backend via WebSocket.
 * All data logic lives in Python — this just receives and displays it.
 */

import { useState, useEffect, useRef, useCallback } from 'react';
import type { GlucoseReading, PumpStatus, BolusEvent, DexcomCredentials } from '../types/glucose';

const WS_URL = 'ws://127.0.0.1:8765/ws';
const API_URL = 'http://127.0.0.1:8765';
const RECONNECT_DELAY = 3000;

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
    timestamp: new Date(raw.timestamp as string),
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
      timestamp: new Date(ext.timestamp as string),
    };
  }
  return {
    batteryPercent: (raw.batteryPercent as number) ?? null,
    insulinRemaining: (raw.insulinRemaining as number) ?? null,
    lastChargeTime: raw.lastChargeTime ? new Date(raw.lastChargeTime as string) : null,
    lastSiteChange: raw.lastSiteChange ? new Date(raw.lastSiteChange as string) : null,
    lastUploadTime: raw.lastUploadedAt ? new Date(raw.lastUploadedAt as string) : null,
    activeExtendedBolus,
  };
}

function parseBolus(raw: Record<string, unknown> | null): BolusEvent | null {
  if (!raw) return null;
  return {
    type: (raw.type as BolusEvent['type']) || 'standard',
    units: raw.units as number,
    carbs: (raw.carbs as number) ?? null,
    timestamp: new Date(raw.timestamp as string),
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
    connectionStatus: 'disconnected',
    dexcomConnected: false,
    tandemConnected: false,
    lastError: null,
  });

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pingTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const connectWebSocket = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;
    setState(prev => ({ ...prev, connectionStatus: 'connecting' }));

    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;

    ws.onopen = () => {
      setState(prev => ({ ...prev, connectionStatus: 'connected', lastError: null }));
      pingTimerRef.current = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'ping' }));
      }, 30000);
    };

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);

        if (msg.type === 'glucose_update' && msg.data) {
          const data = msg.data;
          setState(prev => ({
            ...prev,
            // Keep previous reading if new one is null (Dexcom hiccup) — it'll show as stale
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
      setState(prev => ({ ...prev, connectionStatus: 'disconnected' }));
      reconnectTimerRef.current = setTimeout(connectWebSocket, RECONNECT_DELAY);
    };

    ws.onerror = () => {
      setState(prev => ({ ...prev, connectionStatus: 'error', lastError: 'WebSocket error' }));
    };
  }, []);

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
    await fetch(`${API_URL}/dexcom/disconnect`, { method: 'POST' });
    setState(prev => ({ ...prev, dexcomConnected: false, currentReading: null, glucoseHistory: [] }));
  }, []);

  const connectTandem = useCallback(async (email: string, password: string) => {
    try {
      const resp = await fetch(`${API_URL}/tandem/connect`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      });
      if (!resp.ok) { const err = await resp.json(); throw new Error(err.detail || 'Connection failed'); }
      setState(prev => ({ ...prev, tandemConnected: true }));
      fetch(`${API_URL}/tandem/sync?days=3`, { method: 'POST' });
      return true;
    } catch (err) {
      setState(prev => ({ ...prev, lastError: err instanceof Error ? err.message : 'Connection failed' }));
      return false;
    }
  }, []);

  const syncTandem = useCallback(async (days = 7) => {
    await fetch(`${API_URL}/tandem/sync?days=${days}`, { method: 'POST' });
  }, []);

  // No-op: backend always maintains 24h of history, chart filters client-side
  const requestHistory = useCallback(async (_hours: number) => {}, []);

  useEffect(() => {
    connectWebSocket();
    return () => {
      if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
      if (pingTimerRef.current) clearInterval(pingTimerRef.current);
      wsRef.current?.close();
    };
  }, [connectWebSocket]);

  return {
    ...state,
    connectDexcom, disconnectDexcom,
    connectTandem, syncTandem,
    requestHistory,
  };
}