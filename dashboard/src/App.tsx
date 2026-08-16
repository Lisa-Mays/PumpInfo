import { useState, useCallback, useEffect } from 'react';
import { useBackend } from './hooks/useBackend';
import { LoginScreen } from './components/LoginScreen';
import { Dashboard } from './components/Dashboard';
import type { DexcomCredentials } from './types/glucose';

const API_URL = 'http://127.0.0.1:8765';
const LOGIN_KEY = 'pumpdash_logged_in';

export default function App() {
  const backend = useBackend();
  const [isLoggedIn, setIsLoggedIn] = useState(() => {
    try { return localStorage.getItem(LOGIN_KEY) === '1'; } catch { return false; }
  });
  const [submitting, setSubmitting] = useState(false);

  // On mount, check if backend already has active connections (survives page refresh).
  // Backend may still be starting, so retry every 2s until it responds or 20s pass.
  useEffect(() => {
    const started = Date.now();
    const timer = setInterval(() => {
      if (Date.now() - started > 20000) {
        clearInterval(timer);
        return;
      }
      fetch(`${API_URL}/health`)
        .then(r => r.json())
        .then(data => {
          clearInterval(timer);
          if (data.dexcom) {
            setIsLoggedIn(true);
            try { localStorage.setItem(LOGIN_KEY, '1'); } catch {}
          }
        })
        .catch(() => {});
    }, 2000);
    return () => clearInterval(timer);
  }, []);

  const handleConnect = useCallback(async (
    dexcom: DexcomCredentials,
    tandem?: { email: string; password: string }
  ) => {
    setSubmitting(true);
    try {
      const ok = await backend.connectDexcom(dexcom);
      if (!ok) return;
      if (tandem) await backend.connectTandem(tandem.email, tandem.password);
      setIsLoggedIn(true);
      try { localStorage.setItem(LOGIN_KEY, '1'); } catch {}
    } finally {
      setSubmitting(false);
    }
  }, [backend]);

  const handleDisconnect = useCallback(async () => {
    await backend.disconnectDexcom();
    setIsLoggedIn(false);
    try { localStorage.removeItem(LOGIN_KEY); } catch {}
  }, [backend]);

  // Auto-detect if data starts flowing (backend auto-connected from keychain)
  useEffect(() => {
    if (!isLoggedIn && backend.dexcomConnected && backend.currentReading) {
      setIsLoggedIn(true);
      try { localStorage.setItem(LOGIN_KEY, '1'); } catch {}
    }
  }, [isLoggedIn, backend.dexcomConnected, backend.currentReading]);

  if (!isLoggedIn) {
    return (
      <LoginScreen
        onConnect={handleConnect}
        error={backend.lastError}
        isConnecting={submitting}
      />
    );
  }

  return (
    <Dashboard
      currentReading={backend.currentReading}
      history={backend.glucoseHistory}
      status={backend.connectionStatus === 'connected' && backend.dexcomConnected ? 'connected' : backend.connectionStatus}
      pumpStatus={backend.pumpStatus}
      lastBolus={backend.lastBolus}
      iob={backend.iob}
      dailyCarbs={backend.dailyCarbs}
      onDisconnect={handleDisconnect}
      onRequestHistory={backend.requestHistory}
    />
  );
}