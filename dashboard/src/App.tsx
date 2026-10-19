import { useState, useCallback, useEffect } from 'react';
import { useBackend } from './hooks/useBackend';
import { useSettings } from './hooks/useSettings';
import { Onboarding, ConnectDexcom } from './components/Onboarding';
import { Dashboard } from './components/Dashboard';
import { Dialog, ErrorBanner, TextButton } from './components/ui';
import { NOTICE_VERSION } from './config';

// set once tandem is signed in (or the demo opened), so a relaunch goes straight
// to the dashboard while the backend is still starting
const SIGNED_IN_KEY = 'pumpdash_signed_in';
// set by versions before the tandem sign-in page; counts the same
const LEGACY_LOGIN_KEY = 'pumpdash_logged_in';

function readFlag(): boolean {
  try { return localStorage.getItem(SIGNED_IN_KEY) === '1' || localStorage.getItem(LEGACY_LOGIN_KEY) === '1'; } catch { return false; }
}

function writeFlag(on: boolean) {
  try {
    if (on) localStorage.setItem(SIGNED_IN_KEY, '1');
    else localStorage.removeItem(SIGNED_IN_KEY);
    localStorage.removeItem(LEGACY_LOGIN_KEY);
  } catch { /* storage unavailable: the backend's answer decides next launch */ }
}

export default function App() {
  const backend = useBackend();
  const { settings, update, resetAll } = useSettings();
  const agreed = settings.noticeAgreedVersion >= NOTICE_VERSION;
  // first run (or after signing out / deleting everything) until onboarding finishes
  const [onboarding, setOnboarding] = useState<{ open: boolean; step: number; key: number }>(() => ({
    open: !agreed || !readFlag(), step: agreed ? 3 : 0, key: 0,
  }));
  const [signInProblem, setSignInProblem] = useState<string | null>(null);
  const [signingIn, setSigningIn] = useState(false);
  // delete all data left something behind: say what before starting over
  const [deleteProblem, setDeleteProblem] = useState<string | null>(null);

  const { health, tandemConnected } = backend;
  const tandemReady = health.demo || health.tandemSaved || tandemConnected;

  // the backend has answered: nothing signed in and no demo means the sign-in
  // step, whatever the flag said (a keychain cleared outside the app)
  const signedOutElsewhere = health.known && !tandemReady && !onboarding.open;
  useEffect(() => {
    if (signedOutElsewhere) writeFlag(false);
  }, [signedOutElsewhere]);

  // the dexcom step is offered once; a dexcom sign-in kept from before counts as answered
  useEffect(() => {
    if (deleteProblem) return; // health may still describe the accounts just deleted
    if ((health.dexcomSaved || backend.dexcomConnected) && !health.demo && !settings.dexcomStepDone) update({ dexcomStepDone: true });
  }, [health.dexcomSaved, health.demo, backend.dexcomConnected, settings.dexcomStepDone, update, deleteProblem]);

  const finishOnboarding = useCallback(() => {
    writeFlag(true);
    setOnboarding(o => ({ ...o, open: false }));
  }, []);

  const signedOutTandem = useCallback(() => {
    writeFlag(false);
    setOnboarding(o => ({ open: true, step: 3, key: o.key + 1 }));
  }, []);

  // everything is gone, settings included: start over as a new install
  const deleted = useCallback((problem: string | null) => {
    if (problem) setDeleteProblem(problem);
    else window.location.reload();
  }, []);

  const deleteProblemDialog = deleteProblem && (
    <Dialog title="Delete all data" onClose={() => { resetAll(); window.location.reload(); }}>
      <ErrorBanner message={deleteProblem} />
      <div className="flex justify-end pt-3">
        <TextButton onClick={() => { resetAll(); window.location.reload(); }}>OK</TextButton>
      </div>
    </Dialog>
  );

  const { signInTandem } = backend;
  const signInFromDashboard = useCallback(async () => {
    if (signingIn) return;
    setSigningIn(true);
    const result = await signInTandem(settings.tandemRegion);
    setSigningIn(false);
    if (!result.ok && !result.cancelled) setSignInProblem(result.error ?? 'Could not sign in to Tandem.');
  }, [signInTandem, settings.tandemRegion, signingIn]);

  if (onboarding.open || signedOutElsewhere) {
    return (
      <>
        <Onboarding key={onboarding.key} backend={backend} initialStep={onboarding.open ? onboarding.step : agreed ? 3 : 0}
          onFinish={finishOnboarding} />
        {deleteProblemDialog}
      </>
    );
  }

  const needsDexcomStep = health.known && !settings.dexcomStepDone && !health.demo
    && !health.dexcomSaved && !backend.dexcomConnected;
  if (needsDexcomStep) {
    return (
      <>
        <ConnectDexcom backend={backend} onDone={() => update({ dexcomStepDone: true })} />
        {deleteProblemDialog}
      </>
    );
  }

  return (
    <>
      <Dashboard backend={backend} onSignInTandem={signInFromDashboard} onSignedOutTandem={signedOutTandem} onDeleted={deleted} />
      {deleteProblemDialog}
      {signInProblem && (
        <Dialog title="Tandem sign-in" onClose={() => setSignInProblem(null)}>
          <ErrorBanner message={signInProblem} />
          <div className="flex justify-end pt-3"><TextButton onClick={() => setSignInProblem(null)}>OK</TextButton></div>
        </Dialog>
      )}
    </>
  );
}
