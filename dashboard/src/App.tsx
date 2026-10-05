import { useState, useCallback, useEffect } from 'react';
import { useBackend } from './hooks/useBackend';
import { SetupWizard } from './components/SetupWizard';
import { Dashboard } from './components/Dashboard';
import { apiFetch } from './api';

const LOGIN_KEY = 'pumpdash_logged_in';

function rememberLogin(on: boolean) {
  try {
    if (on) localStorage.setItem(LOGIN_KEY, '1');
    else localStorage.removeItem(LOGIN_KEY);
  } catch { /* storage unavailable: the setup check simply runs again next launch */ }
}

export default function App() {
  const backend = useBackend();
  const [isLoggedIn, setIsLoggedIn] = useState(() => {
    try { return localStorage.getItem(LOGIN_KEY) === '1'; } catch { return false; }
  });
  const [notice, setNotice] = useState<string | null>(null);

  // the backend may already be connected (a page reload, or keychain auto-connect);
  // it may also still be starting, so ask every 2 s for up to 20 s
  useEffect(() => {
    const started = Date.now();
    const timer = setInterval(() => {
      if (Date.now() - started > 20000) {
        clearInterval(timer);
        return;
      }
      apiFetch('/health')
        .then(r => r.json())
        .then(data => {
          clearInterval(timer);
          // saved credentials count: the backend may still be retrying its
          // auto-connect (slow network at boot), and the wizard would be wrong
          if (data.dexcom || data.saved_creds?.dexcom) setIsLoggedIn(true);
        })
        .catch(() => { /* not up yet; the next tick asks again */ });
    }, 2000);
    return () => clearInterval(timer);
  }, []);

  const handleSetupComplete = useCallback(() => setIsLoggedIn(true), []);

  const { disconnectAccounts } = backend;
  const handleDisconnect = useCallback(async () => {
    const outcome = await disconnectAccounts();
    setNotice(outcome === 'cleared' ? null
      : outcome === 'unreachable'
        ? 'PumpDash\'s background service could not be reached, so your saved logins were not removed and it will sign in with them again at next start. Restart PumpDash and disconnect again to forget them.'
        : 'Your saved logins could not be removed from the system keychain, so PumpDash will sign in with them again at next start. Remove the "PumpDash" entries from the keychain (Credential Manager on Windows) to forget them.');
    setIsLoggedIn(false);
    rememberLogin(false);
  }, [disconnectAccounts]);

  // flowing data counts as logged in, whatever the stored flag says
  const loggedIn = isLoggedIn || (backend.dexcomConnected && backend.currentReading != null);

  useEffect(() => {
    if (loggedIn) rememberLogin(true);
  }, [loggedIn]);

  if (!loggedIn) {
    return (
      <SetupWizard
        notice={notice}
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
      status={backend.connectionStatus}
      dexcomConnected={backend.dexcomConnected}
      tandemConnected={backend.tandemConnected}
      pumpStatus={backend.pumpStatus}
      lastBolus={backend.lastBolus}
      iob={backend.iob}
      dailyCarbs={backend.dailyCarbs}
      rejected={backend.rejected}
      refused={backend.refused}
      onDisconnect={handleDisconnect}
    />
  );
}