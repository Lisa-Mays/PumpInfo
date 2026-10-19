// websocket connection to the local backend, plus the account endpoints

import { useState, useEffect, useRef, useCallback } from 'react';
import type { DexcomCredentials, ConnectionStatus } from '../types/glucose';
import { apiFetch, openSocket, tokenReady } from '../api';
import { INITIAL_DATA, applyGlucoseUpdate, applyPumpUpdate, type BackendData } from './backendState';
import { parseHealth, UNKNOWN_HEALTH, type HealthInfo } from './health';
import { runTandemSignIn, signInFailureText, type SignInFlow } from '../tandemSignIn';
import type { TandemRegion } from './useSettings';

const RECONNECT_DELAY = 2000;
const STARTUP_DELAY = 1000;     // brief wait before first WS attempt
const STARTUP_GRACE = 20000;    // the sidecar may still be starting; don't flash errors
const HEALTH_INTERVAL = 60000;
const STARTUP_HEALTH_INTERVAL = 2000; // until the first answer
const RESUME_THROTTLE = 60000;  // a focus asks a paused tandem poller to check again, at most this often
const AFTER_RESET_HISTORY_DELAY = 1500; // demo or real feeds restart after a reset; then reload the chart

export interface SignInRejected {
  dexcom: boolean;
  tandem: boolean;
}

interface BackendState extends BackendData {
  connectionStatus: ConnectionStatus;
  /** the service refused the saved password, or tandem ended its session; polling has stopped */
  rejected: SignInRejected;
  /** the backend on the port turned this app's token down: it isn't this launch's */
  refused: boolean;
  health: HealthInfo;
}

export interface ConnectResult {
  ok: boolean;
  error?: string;
  /** the user closed tandem's sign-in window */
  cancelled?: boolean;
  /** delete all data ran, but something could not be removed (error says what) */
  partial?: boolean;
}

async function send(path: string, method: string, body?: unknown): Promise<ConnectResult & { data?: unknown }> {
  try {
    const resp = await apiFetch(path, {
      method,
      ...(body === undefined ? {} : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
    });
    const text = await resp.text();
    let parsed: unknown;
    try { parsed = text ? JSON.parse(text) : undefined; } catch { parsed = undefined; }
    if (resp.ok) return { ok: true, data: parsed };
    let detail: unknown = parsed && typeof parsed === 'object' ? (parsed as { detail?: unknown }).detail : undefined;
    if (detail === undefined) {
      // not the api's own json: the token check refused this app, which a
      // backend left over from an earlier launch does
      detail = resp.status === 401
        ? 'PumpDash could not reach its own background service. Close PumpDash, end pumpdash-backend in Task Manager if it is still running, and start PumpDash again.'
        : text;
    }
    return { ok: false, error: typeof detail === 'string' && detail ? detail : 'Request failed' };
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : 'PumpDash\'s background service could not be reached.' };
  }
}

export function useBackend() {
  const [state, setState] = useState<BackendState>({
    ...INITIAL_DATA,
    connectionStatus: 'connecting',
    rejected: { dexcom: false, tandem: false },
    refused: false,
    health: UNKNOWN_HEALTH,
  });

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pingTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  // the latest connectWebSocket, for the reconnect timer it schedules on itself
  const connectRef = useRef<() => void>(() => {});
  const healthRef = useRef<() => void>(() => {});
  const lastHealthRef = useRef<HealthInfo>(UNKNOWN_HEALTH);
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
      } else if (msg.type === 'reset') {
        // demo mode turned on or off, or all data deleted: the feeds start over
        setState(prev => ({ ...prev, ...INITIAL_DATA, rejected: { dexcom: false, tandem: false } }));
        setTimeout(() => {
          requestHistory(24);
          healthRef.current();
        }, AFTER_RESET_HISTORY_DELAY);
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

  const checkHealth = useCallback(async (): Promise<boolean> => {
    try {
      const r = await apiFetch('/health');
      if (r.status === 401) {
        setState(prev => ({ ...prev, refused: true }));
        return true;
      }
      if (!r.ok) return false;
      const health = parseHealth(await r.json());
      // dexcom just signed in (startup, demo off): load its full day for the chart
      const before = lastHealthRef.current;
      if (health.dexcom && !before.dexcom && before.known) requestHistory(24);
      lastHealthRef.current = health;
      setState(prev => ({ ...prev, refused: false, rejected: health.rejected, health }));
      return true;
    } catch {
      return false; // not reachable now; the next check asks again
    }
  }, [requestHistory]);

  useEffect(() => {
    healthRef.current = () => { void checkHealth(); };
  }, [checkHealth]);

  const connectDexcom = useCallback(async (creds: DexcomCredentials): Promise<ConnectResult> => {
    const result = await send('/dexcom/connect', 'POST', creds);
    if (result.ok) {
      setState(prev => ({ ...prev, dexcomConnected: true }));
      requestHistory(24);
      void checkHealth();
    }
    return result;
  }, [checkHealth, requestHistory]);

  /** tandem's own sign-in page in its own window, then the code to the backend */
  const signInTandem = useCallback(async (region: TandemRegion): Promise<ConnectResult> => {
    const started = await send('/tandem/auth/start', 'POST', { region });
    if (!started.ok || !started.data) return { ok: false, error: started.error ?? 'Tandem sign-in could not start.' };
    let outcome;
    try {
      outcome = await runTandemSignIn(started.data as SignInFlow);
    } catch (err) {
      return { ok: false, error: typeof err === 'string' ? err : err instanceof Error ? err.message : 'The sign-in window could not open.' };
    }
    if (outcome.kind === 'cancelled') return { ok: false, cancelled: true };
    if (outcome.kind === 'failed') return { ok: false, error: signInFailureText(outcome) };
    // the backend fetches and pushes pump data as part of finishing
    const done = await send('/tandem/auth/complete', 'POST', {
      state: outcome.state, code: outcome.code, cookies: outcome.cookies,
    });
    if (done.ok) {
      setState(prev => ({ ...prev, tandemConnected: true, rejected: { ...prev.rejected, tandem: false } }));
      void checkHealth();
    }
    return { ok: done.ok, error: done.error };
  }, [checkHealth]);

  const signOutTandem = useCallback(async (): Promise<ConnectResult> => {
    const result = await send('/tandem/signout', 'POST');
    setState(prev => ({
      ...prev, tandemConnected: false, pumpStatus: INITIAL_DATA.pumpStatus, lastBolus: null, iob: null, dailyCarbs: null,
      rejected: { ...prev.rejected, tandem: false },
    }));
    void checkHealth();
    return result;
  }, [checkHealth]);

  const signOutDexcom = useCallback(async (): Promise<ConnectResult> => {
    const result = await send('/dexcom/signout', 'POST');
    setState(prev => ({ ...prev, dexcomConnected: false, rejected: { ...prev.rejected, dexcom: false } }));
    void checkHealth();
    return result;
  }, [checkHealth]);

  const setDemo = useCallback(async (enabled: boolean): Promise<ConnectResult> => {
    const result = await send('/demo', 'POST', { enabled });
    void checkHealth();
    return result;
  }, [checkHealth]);

  /** sign out of both, forget both sign-ins, erase the data folder. ok false
   *  when something could not be removed (the message says what) */
  const deleteAllData = useCallback(async (): Promise<ConnectResult> => {
    const result = await send('/data', 'DELETE');
    if (!result.ok) return result;
    const body = (result.data ?? {}) as { keychain?: boolean; files?: boolean; keychainHint?: string; filesHint?: string };
    if (body.keychain === false) {
      const hint = body.keychainHint ?? 'Remove the "PumpDash" entries in Credential Manager.';
      return { ok: false, partial: true, error: `Everything else was deleted, but your Tandem and Dexcom sign-ins could not all be removed. ${hint}` };
    }
    if (body.files === false) {
      const hint = body.filesHint ?? 'Close PumpDash and delete %APPDATA%\\PumpDash.';
      return { ok: false, partial: true, error: `Everything else was deleted, but some files in PumpDash's data folder could not be removed. ${hint}` };
    }
    return { ok: true };
  }, []);

  useEffect(() => {
    let startupTimer: ReturnType<typeof setTimeout> | undefined;
    let healthTimer: ReturnType<typeof setTimeout> | undefined;
    let unmounted = false;
    const loop = (first: boolean) => {
      void checkHealth().then(answered => {
        if (unmounted) return;
        // fast until the backend first answers, then every minute
        const wait = first && !answered && Date.now() - startTime < STARTUP_GRACE ? STARTUP_HEALTH_INTERVAL : HEALTH_INTERVAL;
        healthTimer = setTimeout(() => loop(first && !answered), wait);
      });
    };
    // a window brought back asks a tandem poller paused after repeated failures to check again
    let lastResume = 0;
    const onFocus = () => {
      if (Date.now() - lastResume < RESUME_THROTTLE) return;
      lastResume = Date.now();
      apiFetch('/tandem/resume', { method: 'POST' }).catch(() => { /* not reachable now */ });
    };
    window.addEventListener('focus', onFocus);
    tokenReady.then(() => {
      if (unmounted) return;
      startupTimer = setTimeout(connectWebSocket, STARTUP_DELAY);
      loop(true);
    });
    return () => {
      unmounted = true;
      window.removeEventListener('focus', onFocus);
      clearTimeout(startupTimer);
      clearTimeout(healthTimer);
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
  }, [connectWebSocket, checkHealth, startTime]);

  return {
    ...state,
    connectDexcom, signInTandem, signOutTandem, signOutDexcom, setDemo, deleteAllData,
    refreshHealth: checkHealth,
  };
}

export type Backend = ReturnType<typeof useBackend>;
