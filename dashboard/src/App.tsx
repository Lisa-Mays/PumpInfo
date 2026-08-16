import { useState, useCallback, useEffect } from 'react';
import { useBackend } from './hooks/useBackend';
import { SetupWizard } from './components/SetupWizard';
import { Dashboard } from './components/Dashboard';

const API_URL = 'http://127.0.0.1:8765';
const LOGIN_KEY = 'pumpdash_logged_in';

export default function App() {
  const backend = useBackend();
  const [isLoggedIn, setIsLoggedIn] = useState(() => {
    try { return localStorage.getItem(LOGIN_KEY) === '1'; } catch { return false; }
  });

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

  const handleSetupComplete = useCallback(() => {
    setIsLoggedIn(true);
    try { localStorage.setItem(LOGIN_KEY, '1'); } catch {}
  }, []);

  const handleDisconnect = useCallback(async () => {
    await backend.disconnectDexcom();
    setIsLoggedIn(false);
    try { localStorage.removeItem(LOGIN_KEY); } catch {}
  }, [backend]);

  // Backend may auto-connect from the keychain; flowing data counts as logged in
  const loggedIn = isLoggedIn || (backend.dexcomConnected && backend.currentReading != null);

  useEffect(() => {
    if (loggedIn) {
      try { localStorage.setItem(LOGIN_KEY, '1'); } catch {}
    }
  }, [loggedIn]);

  if (!loggedIn) {
    return (
      <SetupWizard
        onConnectTandem={backend.connectTandem}
        onConnectDexcom={backend.connectDexcom}
        onComplete={handleSetupComplete}
      />
    );
  }

  return (
    <Dashboard
      currentReading={backend.currentReading}
      history={backend.glucoseHistory}
      glucoseSource={backend.glucoseSource}
      status={backend.connectionStatus === 'connected' && backend.dexcomConnected ? 'connected' : backend.connectionStatus}
      wsStatus={backend.connectionStatus}
      dexcomConnected={backend.dexcomConnected}
      tandemConnected={backend.tandemConnected}
      pumpStatus={backend.pumpStatus}
      lastBolus={backend.lastBolus}
      iob={backend.iob}
      dailyCarbs={backend.dailyCarbs}
      onDisconnect={handleDisconnect}
      onRequestHistory={backend.requestHistory}
    />
  );
}