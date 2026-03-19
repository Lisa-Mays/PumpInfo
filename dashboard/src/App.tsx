import { useState, useCallback } from 'react';
import { useBackend } from './hooks/useBackend';
import { LoginScreen } from './components/LoginScreen';
import { Dashboard } from './components/Dashboard';
import type { DexcomCredentials } from './types/glucose';

export default function App() {
  const backend = useBackend();
  const [isLoggedIn, setIsLoggedIn] = useState(false);

  const handleConnect = useCallback(async (
    dexcom: DexcomCredentials,
    tandem?: { email: string; password: string }
  ) => {
    const ok = await backend.connectDexcom(dexcom);
    if (!ok) return;
    if (tandem) await backend.connectTandem(tandem.email, tandem.password);
    setIsLoggedIn(true);
  }, [backend]);

  const handleDisconnect = useCallback(async () => {
    await backend.disconnectDexcom();
    setIsLoggedIn(false);
  }, [backend]);

  if (!isLoggedIn && backend.dexcomConnected && backend.currentReading) {
    setIsLoggedIn(true);
  }

  if (!isLoggedIn) {
    return (
      <LoginScreen
        onConnect={handleConnect}
        error={backend.lastError}
        isConnecting={backend.connectionStatus === 'connecting'}
      />
    );
  }

  return (
    <Dashboard
      currentReading={backend.currentReading}
      history={backend.glucoseHistory}
      status={backend.dexcomConnected ? 'connected' : backend.connectionStatus}
      pumpStatus={backend.pumpStatus}
      lastBolus={backend.lastBolus}
      iob={backend.iob}
      dailyCarbs={backend.dailyCarbs}
      onDisconnect={handleDisconnect}
      onRequestHistory={backend.requestHistory}
    />
  );
}