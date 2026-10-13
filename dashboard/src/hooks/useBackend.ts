// websocket connection to the local backend, plus the account endpoints

import { useState, useEffect, useRef, useCallback } from 'react';
import type { DexcomCredentials, ConnectionStatus } from '../types/glucose';
import { apiFetch, openSocket, tokenReady } from '../api';
import { INITIAL_DATA, applyGlucoseUpdate, applyPumpUpdate, type BackendData } from './backendState';

const RECONNECT_DELAY = 2000;
const STARTUP_DELAY = 1000;     // brief wait before first WS attempt
const STARTUP_GRACE = 20000;    // the sidecar may still be starting; don't flash errors
const HEALTH_INTERVAL = 60000;

export interface SignInRejected {
  dexcom: boolean;
  tandem: boolean;
}

interface BackendState extends BackendData {
  connectionStatus: ConnectionStatus;
  /** the service refused the saved password; the backend has stopped or is waiting to retry */
  rejected: SignInRejected;
  /** the backend on the port turned this app's token down: it isn't this launch's */
  refused: boolean;
}

export interface ConnectResult {
  ok: boolean;
  error?: string;
}

async function postJson(path: string, body: unknown): Promise<ConnectResult> {
  try {
    const resp = await apiFetch(path, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (resp.ok) return { ok: true };
    const text = await resp.text();
    let detail: unknown;
    try {
      detail = JSON.parse(text).detail;
    } catch {
      // not the api's own json: the token check refused this app, which a
      // backend left over from an earlier launch does
      detail = resp.status === 401
        ? 'PumpDash could not reach its own background service. Close PumpDash, end pumpdash-backend in Task Manager if it is still running, and start PumpDash again.'
        : text;
    }
    return { ok: false, error: typeof detail === 'string' && detail ? detail : 'Connection failed' };
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : 'Connection failed' };
  }
}

export function useBackend() {
  const [state, setState] = useState<BackendState>({
    ...INITIAL_DATA,
    connectionStatus: 'connecting',
    rejected: { dexcom: false, tandem: false },
    refused: false,
  });

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pingTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  // the latest connectWebSocket, for the reconnect timer it schedules on itself
  const connectRef = useRef<() => void>(() => {});
  const [startTime] = useState(() => Date.now());

  const isStartupPhase = useCallback(() => Date.now() - startTime < STARTUP_GRACE, [startTime]);

  const requestHistory = useCallback(async (hours: number) => {
    try {
      await apiFetch(`/dexcom/history?hours=${hours}`, { method: 'POST' });
    } catch {
      // backend not reachable; the next reconnect asks again
    }
  }, []);

  const connectWebSocket = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN || wsRef.current?.readyState === WebSocket.CONNECTING) return;
    setState(prev => ({ ...prev, connectionStatus: 'connecting' }));

    const ws = openSocket();
    wsRef.current = ws;

    ws.onopen = () => {
      setState(prev => ({ ...prev, connectionStatus: 'connected' }));
      pingTimerRef.current = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'ping' }));
      }, 30000);
      // (re)load 24h history on every connect; pump data arrives on its own:
      // the backend sends it on connect and pushes every update after that
      requestHistory(24);
    };

    ws.onmessage = (event) => {
      let msg: { type?: string; data?: Record<string, unknown> };
      try {
        msg = JSON.parse(event.data);
      } catch (err) {
        console.error('[WS] Parse error:', err);
        return;
      }
      const data = msg.data;
      if (!data) return;
      if (msg.type === 'glucose_update') {
        setState(prev => ({ ...prev, ...applyGlucoseUpdate(prev, data) }));
      } else if (msg.type === 'pump_update') {
        setState(prev => ({ ...prev, ...applyPumpUpdate(prev, data) }));
      }
    };

    ws.onclose = () => {
      if (pingTimerRef.current) clearInterval(pingTimerRef.current);
      if (!isStartupPhase()) {
        setState(prev => ({ ...prev, connectionStatus: 'disconnected' }));
      }
      reconnectTimerRef.current = setTimeout(() => connectRef.current(), RECONNECT_DELAY);
    };

    ws.onerror = () => {
      if (!isStartupPhase()) {
        setState(prev => ({ ...prev, connectionStatus: 'error' }));
      }
    };
  }, [requestHistory, isStartupPhase]);

  useEffect(() => {
    connectRef.current = connectWebSocket;
  }, [connectWebSocket]);

  const connectDexcom = useCallback(async (creds: DexcomCredentials): Promise<ConnectResult> => {
    const result = await postJson('/dexcom/connect', creds);
    if (result.ok) setState(prev => ({ ...prev, dexcomConnected: true }));
    return result;
  }, []);

  const connectTandem = useCallback(async (email: string, password: string): Promise<ConnectResult> => {
    // the backend fetches and pushes pump data as part of connecting
    const result = await postJson('/tandem/connect', { email, password });
    if (result.ok) setState(prev => ({ ...prev, tandemConnected: true }));
    return result;
  }, []);

  /** stop both feeds and forget both accounts. 'kept' when the backend could
   *  not clear the keychain, 'unreachable' when it could not be asked (down,
   *  or another copy's backend that refuses this app) */
  const disconnectAccounts = useCallback(async (): Promise<'cleared' | 'kept' | 'unreachable'> => {
    const post = (path: string) => apiFetch(path, { method: 'POST' }).catch(() => null);
    await Promise.all([post('/dexcom/disconnect'), post('/tandem/disconnect')]);
    const cleared = await apiFetch('/credentials', { method: 'DELETE' }).catch(() => null);
    setState(prev => ({ ...prev, ...INITIAL_DATA, rejected: { dexcom: false, tandem: false } }));
    if (!cleared || cleared.status === 401) return 'unreachable';
    return cleared.ok ? 'cleared' : 'kept';
  }, []);

  useEffect(() => {
    let startupTimer: ReturnType<typeof setTimeout> | undefined;
    let unmounted = false;
    const checkHealth = () => {
      apiFetch('/health')
        .then(async r => {
          if (r.status === 401) {
            if (!unmounted) setState(prev => ({ ...prev, refused: true }));
            return;
          }
          if (!r.ok) return;
          const data = await r.json();
          if (unmounted) return;
          setState(prev => ({
            ...prev,
            refused: false,
            rejected: { dexcom: data.rejected?.dexcom === true, tandem: data.rejected?.tandem === true },
          }));
        })
        .catch(() => { /* not reachable now; the next check asks again */ });
    };
    const healthTimer = setInterval(checkHealth, HEALTH_INTERVAL);
    tokenReady.then(() => {
      if (unmounted) return;
      startupTimer = setTimeout(connectWebSocket, STARTUP_DELAY);
      checkHealth();
    });
    return () => {
      unmounted = true;
      clearTimeout(startupTimer);
      clearInterval(healthTimer);
      if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
      if (pingTimerRef.current) clearInterval(pingTimerRef.current);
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
    connectDexcom, connectTandem, disconnectAccounts,
  };
}
