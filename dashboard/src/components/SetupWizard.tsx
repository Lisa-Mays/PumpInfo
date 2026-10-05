import { useState } from 'react';
import type { ConnectResult } from '../hooks/useBackend';
import type { DexcomCredentials } from '../types/glucose';

interface Props {
  /** shown above the first step, e.g. a problem left over from disconnecting */
  notice?: string | null;
  onConnectTandem: (email: string, password: string) => Promise<ConnectResult>;
  onConnectDexcom: (creds: DexcomCredentials) => Promise<ConnectResult>;
  onComplete: () => void;
}

type Phase = 'idle' | 'pending' | 'success';

const inputStyle = {
  background: 'var(--bg-primary)', border: '1px solid var(--border)', color: 'var(--text-primary)',
  borderRadius: '8px', padding: '12px 14px', width: '100%', fontSize: '14px', outline: 'none',
  fontFamily: 'var(--font-body)', boxSizing: 'border-box' as const,
};

const labelStyle = {
  display: 'block', marginBottom: '6px', fontSize: '13px', fontWeight: 500,
  color: 'var(--text-primary)', fontFamily: 'var(--font-body)',
};

const helperStyle = { color: 'var(--text-muted)', fontSize: '13px', fontFamily: 'var(--font-body)' };

const fieldGroup = { display: 'flex', flexDirection: 'column' as const, gap: '16px' };

function StepDots({ current }: { current: number }) {
  return (
    <div className="flex items-center justify-center mb-6">
      {[0, 1, 2, 3].map(i => (
        <div key={i} className="flex items-center">
          {i > 0 && (
            <div className="w-10 h-px transition-colors" style={{ background: i <= current ? 'var(--accent)' : 'var(--border)' }} />
          )}
          <div
            className="w-2.5 h-2.5 rounded-full transition-colors"
            style={{
              background: i <= current ? 'var(--accent)' : 'var(--pill-bg)',
              border: `1px solid ${i <= current ? 'var(--accent)' : 'var(--pill-border)'}`,
              boxShadow: i === current ? '0 0 8px var(--accent)' : 'none',
            }}
          />
        </div>
      ))}
    </div>
  );
}

function Checkmark({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="20 6 9 17 4 12" />
    </svg>
  );
}

function VerifyButton({ phase, pendingLabel, disabled }: { phase: Phase; pendingLabel: string; disabled: boolean }) {
  return (
    <button type="submit" disabled={disabled || phase !== 'idle'}
      className="w-full py-3 rounded-lg font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
      style={{
        background: phase === 'success' ? 'var(--glucose-in-range)' : 'var(--accent)',
        color: phase === 'success' ? '#fff' : 'var(--accent-contrast)',
        fontFamily: 'var(--font-body)',
        opacity: phase === 'success' ? 1 : undefined,
      }}>
      {phase === 'pending' ? (
        <span className="flex items-center justify-center gap-2">
          <span className="w-4 h-4 border-2 border-current border-t-transparent rounded-full animate-spin" />
          {pendingLabel}
        </span>
      ) : phase === 'success' ? (
        <span className="flex items-center justify-center gap-2"><Checkmark />Connected</span>
      ) : 'Verify & Continue'}
    </button>
  );
}

function ErrorBanner({ message }: { message: string }) {
  return (
    <div role="alert" className="p-3 rounded-lg text-sm" style={{
      background: 'color-mix(in srgb, var(--status-danger) 10%, transparent)',
      border: '1px solid color-mix(in srgb, var(--status-danger) 30%, transparent)',
      color: 'var(--status-danger)',
    }}>
      {message}
    </div>
  );
}

export function SetupWizard({ notice, onConnectTandem, onConnectDexcom, onComplete }: Props) {
  const [step, setStep] = useState(0);
  const [phase, setPhase] = useState<Phase>('idle');
  const [error, setError] = useState<string | null>(null);
  const [tandemEmail, setTandemEmail] = useState('');
  const [tandemPass, setTandemPass] = useState('');
  const [dexUser, setDexUser] = useState('');
  const [dexPass, setDexPass] = useState('');
  const [region, setRegion] = useState<'us' | 'ous' | 'jp'>('us');

  const goTo = (i: number) => { setStep(i); setPhase('idle'); setError(null); };

  const submitTandem = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tandemEmail || !tandemPass || phase !== 'idle') return;
    setPhase('pending'); setError(null);
    const res = await onConnectTandem(tandemEmail, tandemPass);
    if (res.ok) {
      setPhase('success');
      setTimeout(() => goTo(2), 600);
    } else {
      setPhase('idle');
      setError(res.error ?? 'Could not connect to Tandem Source.');
    }
  };

  const submitDexcom = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!dexUser || !dexPass || phase !== 'idle') return;
    setPhase('pending'); setError(null);
    const res = await onConnectDexcom({ username: dexUser, password: dexPass, region });
    if (res.ok) {
      setPhase('success');
      setTimeout(() => goTo(3), 600);
    } else {
      setPhase('idle');
      setError(res.error ?? 'Could not connect to Dexcom.');
    }
  };

  return (
    // margin: auto centers it, and unlike flex centering lets a step taller
    // than a short window scroll instead of losing its top
    <div style={{ display: 'flex', height: '100vh', overflowY: 'auto', padding: '16px 0' }}>
      <div style={{ width: '480px', maxWidth: '92vw', margin: 'auto' }}>
        <StepDots current={step} />
        <div key={step} className="wizard-step-in"
          style={{ background: 'var(--bg-secondary)', border: '1px solid var(--border)', borderRadius: '16px', padding: '32px' }}>
          {(step === 1 || step === 2) && (
            <button type="button" onClick={() => goTo(step - 1)} disabled={phase === 'pending'}
              className="bg-transparent border-none cursor-pointer transition-colors disabled:opacity-40 disabled:cursor-default"
              style={{ ...helperStyle, display: 'block', padding: 0, marginBottom: '16px' }}>
              ← Back
            </button>
          )}

          {step === 0 && notice && <ErrorBanner message={notice} />}
          {step === 0 && (
            <div style={{ textAlign: 'center', padding: '32px 0' }}>
              <h1 style={{ fontSize: '36px', fontWeight: 700, margin: 0, color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>PumpDash</h1>
              <p style={{ ...helperStyle, fontSize: '14px', marginTop: '12px' }}>Real-time dashboard for Dexcom G7 + Tandem Mobi</p>
              <button autoFocus onClick={() => goTo(1)}
                className="transition-colors"
                style={{ marginTop: '36px', padding: '12px 40px', borderRadius: '8px', border: 'none', cursor: 'pointer', fontWeight: 500, fontSize: '15px', color: 'var(--accent-contrast)', background: 'var(--accent)', fontFamily: 'var(--font-body)' }}>
                Get Started
              </button>
            </div>
          )}

          {step === 1 && (
            <form onSubmit={submitTandem} style={fieldGroup}>
              <div style={{ marginBottom: '4px' }}>
                <h2 style={{ fontSize: '22px', fontWeight: 600, margin: 0, color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>Connect Tandem Source</h2>
                <p style={{ ...helperStyle, marginTop: '6px' }}>Use the same login as source.tandemdiabetes.com</p>
              </div>
              {error && <ErrorBanner message={error} />}
              <div>
                <label htmlFor="tandem-email" style={labelStyle}>Email</label>
                <input id="tandem-email" type="text" value={tandemEmail} onChange={e => setTandemEmail(e.target.value)} style={inputStyle}
                  placeholder="your@email.com" autoFocus disabled={phase === 'pending'} />
              </div>
              <div>
                <label htmlFor="tandem-password" style={labelStyle}>Password</label>
                <input id="tandem-password" type="password" value={tandemPass} onChange={e => setTandemPass(e.target.value)} style={inputStyle}
                  placeholder="••••••••" disabled={phase === 'pending'} />
              </div>
              <VerifyButton phase={phase} pendingLabel="Verifying with Tandem Source…" disabled={!tandemEmail || !tandemPass} />
              <button type="button" onClick={() => goTo(2)} disabled={phase !== 'idle'}
                className="bg-transparent border-none cursor-pointer disabled:opacity-40"
                style={{ ...helperStyle, margin: '0 auto', textDecoration: 'underline', padding: 0 }}>
                Skip for now
              </button>
            </form>
          )}

          {step === 2 && (
            <form onSubmit={submitDexcom} style={fieldGroup}>
              <h2 style={{ fontSize: '22px', fontWeight: 600, margin: 0, color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>Connect Dexcom</h2>
              <div style={{ padding: '12px 14px', borderRadius: '8px', fontSize: '13px', lineHeight: 1.6, background: 'var(--pill-accent-bg)', border: '1px solid var(--pill-accent-border)', color: 'var(--pill-accent-text)', fontFamily: 'var(--font-body)' }}>
                Log in with the Dexcom account of the person who wears the sensor — not a Follow or caregiver account. Sharing must be turned on in their Dexcom app.
              </div>
              {error && <ErrorBanner message={error} />}
              <div>
                <label htmlFor="dexcom-user" style={labelStyle}>Username / Email</label>
                <input id="dexcom-user" type="text" value={dexUser} onChange={e => setDexUser(e.target.value)} style={inputStyle}
                  placeholder="your@email.com" autoFocus disabled={phase === 'pending'} />
              </div>
              <div>
                <label htmlFor="dexcom-password" style={labelStyle}>Password</label>
                <input id="dexcom-password" type="password" value={dexPass} onChange={e => setDexPass(e.target.value)} style={inputStyle}
                  placeholder="••••••••" disabled={phase === 'pending'} />
              </div>
              <div>
                <label htmlFor="dexcom-region" style={labelStyle}>Region</label>
                <select id="dexcom-region" value={region} onChange={e => setRegion(e.target.value as 'us' | 'ous' | 'jp')} style={inputStyle} disabled={phase === 'pending'}>
                  <option value="us">United States</option>
                  <option value="ous">Outside US</option>
                  <option value="jp">Japan</option>
                </select>
              </div>
              <VerifyButton phase={phase} pendingLabel="Verifying with Dexcom…" disabled={!dexUser || !dexPass} />
            </form>
          )}

          {step === 3 && (
            <div style={{ textAlign: 'center', padding: '32px 0' }}>
              <div style={{ width: '48px', height: '48px', borderRadius: '50%', display: 'flex', alignItems: 'center', justifyContent: 'center', margin: '0 auto', background: 'var(--glucose-in-range)', color: '#fff' }}>
                <Checkmark size={24} />
              </div>
              <h2 style={{ fontSize: '22px', fontWeight: 600, marginTop: '20px', color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>You're all set</h2>
              <p style={{ ...helperStyle, fontSize: '14px', marginTop: '8px' }}>PumpDash will keep itself signed in on this computer.</p>
              <p style={{ ...helperStyle, fontSize: '14px', marginTop: '4px' }}>Data starts flowing within a minute.</p>
              <button autoFocus onClick={onComplete}
                className="transition-colors"
                style={{ marginTop: '32px', padding: '12px 40px', borderRadius: '8px', border: 'none', cursor: 'pointer', fontWeight: 500, fontSize: '15px', color: 'var(--accent-contrast)', background: 'var(--accent)', fontFamily: 'var(--font-body)' }}>
                Open Dashboard
              </button>
            </div>
          )}
        </div>

        {(step === 1 || step === 2) && (
          <p style={{ ...helperStyle, textAlign: 'center', marginTop: '12px' }}>
            Credentials stored in OS keychain. Not sent to any third party.
          </p>
        )}
      </div>
    </div>
  );
}
