import { useState } from 'react';
import type { DexcomCredentials } from '../types/glucose';

export type ConnectResult = { ok: boolean; error?: string };

interface Props {
  onConnectTandem: (email: string, password: string) => Promise<ConnectResult>;
  onConnectDexcom: (creds: DexcomCredentials) => Promise<ConnectResult>;
  onComplete: () => void;
}

type Phase = 'idle' | 'pending' | 'success';

const inputStyle = {
  background: 'var(--bg-primary)', border: '1px solid var(--border)', color: 'var(--text-primary)',
  borderRadius: '8px', padding: '10px 12px', width: '100%', fontSize: '13px', outline: 'none',
  fontFamily: 'var(--font-body)',
};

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
      className="w-full py-3 rounded-lg font-medium text-white transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
      style={{
        background: phase === 'success' ? 'var(--glucose-in-range)' : 'var(--accent)',
        fontFamily: 'var(--font-body)',
        opacity: phase === 'success' ? 1 : undefined,
      }}>
      {phase === 'pending' ? (
        <span className="flex items-center justify-center gap-2">
          <span className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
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
    <div className="p-3 rounded-lg text-sm" style={{ background: 'rgba(239,68,68,0.1)', border: '1px solid rgba(239,68,68,0.3)', color: '#f87171' }}>
      {message}
    </div>
  );
}

export function SetupWizard({ onConnectTandem, onConnectDexcom, onComplete }: Props) {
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

  const labelStyle = { color: 'var(--text-muted)' };

  return (
    <div className="flex items-center justify-center h-screen" style={{ background: 'var(--bg-primary)' }}>
      <div className="w-[440px]">
        <StepDots current={step} />
        <div key={step} className="wizard-step-in relative p-8 rounded-2xl" style={{ background: 'var(--bg-secondary)', border: '1px solid var(--border)' }}>
          {(step === 1 || step === 2) && (
            <button type="button" onClick={() => goTo(step - 1)} disabled={phase === 'pending'}
              className="absolute top-4 left-4 text-xs bg-transparent border-none cursor-pointer transition-colors disabled:opacity-40 disabled:cursor-default"
              style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-body)' }}>
              ← Back
            </button>
          )}

          {step === 0 && (
            <div className="text-center py-8">
              <h1 className="text-4xl font-bold" style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>PumpDash</h1>
              <p className="text-sm mt-3" style={labelStyle}>Real-time dashboard for Dexcom G7 + Tandem Mobi</p>
              <button autoFocus onClick={() => goTo(1)}
                className="mt-10 px-10 py-3 rounded-lg font-medium text-white transition-colors"
                style={{ background: 'var(--accent)', fontFamily: 'var(--font-body)' }}>
                Get Started
              </button>
            </div>
          )}

          {step === 1 && (
            <form onSubmit={submitTandem} className="space-y-4 pt-4">
              <div>
                <h2 className="text-xl font-semibold" style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>Connect Tandem Source</h2>
                <p className="text-xs mt-1" style={labelStyle}>Use the same login as source.tandemdiabetes.com</p>
              </div>
              {error && <ErrorBanner message={error} />}
              <div>
                <label className="block text-xs mb-1" style={labelStyle}>Email</label>
                <input type="text" value={tandemEmail} onChange={e => setTandemEmail(e.target.value)} style={inputStyle}
                  placeholder="your@email.com" autoFocus disabled={phase === 'pending'} />
              </div>
              <div>
                <label className="block text-xs mb-1" style={labelStyle}>Password</label>
                <input type="password" value={tandemPass} onChange={e => setTandemPass(e.target.value)} style={inputStyle}
                  placeholder="••••••••" disabled={phase === 'pending'} />
              </div>
              <VerifyButton phase={phase} pendingLabel="Verifying with Tandem Source…" disabled={!tandemEmail || !tandemPass} />
              <button type="button" onClick={() => goTo(2)} disabled={phase !== 'idle'}
                className="block mx-auto text-xs underline bg-transparent border-none cursor-pointer disabled:opacity-40"
                style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-body)' }}>
                Skip for now
              </button>
            </form>
          )}

          {step === 2 && (
            <form onSubmit={submitDexcom} className="space-y-4 pt-4">
              <div>
                <h2 className="text-xl font-semibold" style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>Connect Dexcom</h2>
              </div>
              <div className="p-3 rounded-lg text-xs leading-relaxed" style={{ background: 'var(--pill-accent-bg)', border: '1px solid var(--pill-accent-border)', color: 'var(--pill-accent-text)' }}>
                Log in with the Dexcom account of the person who wears the sensor — not a Follow or caregiver account. Sharing must be turned on in their Dexcom app.
              </div>
              {error && <ErrorBanner message={error} />}
              <div>
                <label className="block text-xs mb-1" style={labelStyle}>Username / Email</label>
                <input type="text" value={dexUser} onChange={e => setDexUser(e.target.value)} style={inputStyle}
                  placeholder="your@email.com" autoFocus disabled={phase === 'pending'} />
              </div>
              <div>
                <label className="block text-xs mb-1" style={labelStyle}>Password</label>
                <input type="password" value={dexPass} onChange={e => setDexPass(e.target.value)} style={inputStyle}
                  placeholder="••••••••" disabled={phase === 'pending'} />
              </div>
              <div>
                <label className="block text-xs mb-1" style={labelStyle}>Region</label>
                <select value={region} onChange={e => setRegion(e.target.value as 'us' | 'ous' | 'jp')} style={inputStyle} disabled={phase === 'pending'}>
                  <option value="us">United States</option>
                  <option value="ous">Outside US</option>
                  <option value="jp">Japan</option>
                </select>
              </div>
              <VerifyButton phase={phase} pendingLabel="Verifying with Dexcom…" disabled={!dexUser || !dexPass} />
            </form>
          )}

          {step === 3 && (
            <div className="text-center py-8">
              <div className="w-12 h-12 rounded-full flex items-center justify-center mx-auto"
                style={{ background: 'var(--glucose-in-range)', color: '#fff' }}>
                <Checkmark size={24} />
              </div>
              <h2 className="text-xl font-semibold mt-5" style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>You're all set</h2>
              <p className="text-sm mt-2" style={labelStyle}>PumpDash will keep itself signed in on this computer.</p>
              <p className="text-sm mt-1" style={labelStyle}>Data starts flowing within a minute.</p>
              <button autoFocus onClick={onComplete}
                className="mt-8 px-10 py-3 rounded-lg font-medium text-white transition-colors"
                style={{ background: 'var(--accent)', fontFamily: 'var(--font-body)' }}>
                Open Dashboard
              </button>
            </div>
          )}
        </div>

        {(step === 1 || step === 2) && (
          <p className="text-xs text-center mt-3" style={{ color: 'var(--text-muted)' }}>
            Credentials stored in OS keychain. Not sent to any third party.
          </p>
        )}
      </div>
    </div>
  );
}
