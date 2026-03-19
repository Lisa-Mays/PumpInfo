import { useState } from 'react';
import type { DexcomCredentials } from '../types/glucose';

interface Props {
  onConnect: (dexcom: DexcomCredentials, tandem?: { email: string; password: string }) => void;
  error: string | null;
  isConnecting: boolean;
}

export function LoginScreen({ onConnect, error, isConnecting }: Props) {
  const [dexUser, setDexUser] = useState('');
  const [dexPass, setDexPass] = useState('');
  const [region, setRegion] = useState<'us' | 'ous' | 'jp'>('us');
  const [tandemEmail, setTandemEmail] = useState('');
  const [tandemPass, setTandemPass] = useState('');

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!dexUser || !dexPass) return;
    const tandem = tandemEmail && tandemPass ? { email: tandemEmail, password: tandemPass } : undefined;
    onConnect({ username: dexUser, password: dexPass, region }, tandem);
  };

  const inputStyle = {
    background: 'var(--bg-primary)', border: '1px solid var(--border)', color: 'var(--text-primary)',
    borderRadius: '8px', padding: '8px 12px', width: '100%', fontSize: '13px', outline: 'none',
    fontFamily: 'var(--font-body)',
  };

  return (
    <div className="flex items-center justify-center h-screen" style={{ background: 'var(--bg-primary)' }}>
      <form onSubmit={handleSubmit} className="w-[520px] p-8 rounded-2xl" style={{ background: 'var(--bg-secondary)', border: '1px solid var(--border)' }}>
        <div className="text-center mb-6">
          <h1 className="text-3xl font-bold" style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>PumpDash</h1>
          <p className="text-sm mt-1" style={{ color: 'var(--text-muted)' }}>Glucose & Pump Monitor</p>
        </div>

        {error && (
          <div className="mb-4 p-3 rounded-lg text-sm" style={{ background: 'rgba(239,68,68,0.1)', border: '1px solid rgba(239,68,68,0.3)', color: '#f87171' }}>
            {error}
          </div>
        )}

        <div className="grid grid-cols-2 gap-6">
          <div className="space-y-3">
            <h2 className="text-sm font-semibold uppercase tracking-wider" style={{ color: 'var(--accent)' }}>Dexcom Follow</h2>
            <p className="text-[10px] -mt-1 mb-1" style={{ color: 'var(--text-muted)' }}>
              Use your actual Dexcom login, not your follow account. Sharing must be enabled in the Dexcom app.
            </p>
            <div>
              <label className="block text-xs mb-1" style={{ color: 'var(--text-muted)' }}>Username / Email</label>
              <input type="text" value={dexUser} onChange={e => setDexUser(e.target.value)} style={inputStyle} placeholder="your@email.com" autoFocus />
            </div>
            <div>
              <label className="block text-xs mb-1" style={{ color: 'var(--text-muted)' }}>Password</label>
              <input type="password" value={dexPass} onChange={e => setDexPass(e.target.value)} style={inputStyle} placeholder="••••••••" />
            </div>
            <div>
              <label className="block text-xs mb-1" style={{ color: 'var(--text-muted)' }}>Region</label>
              <select value={region} onChange={e => setRegion(e.target.value as 'us' | 'ous' | 'jp')} style={inputStyle}>
                <option value="us">United States</option>
                <option value="ous">Outside US</option>
                <option value="jp">Japan</option>
              </select>
            </div>
          </div>

          <div className="space-y-3">
            <h2 className="text-sm font-semibold uppercase tracking-wider" style={{ color: 'var(--glucose-in-range)' }}>
              Tandem Source <span className="font-normal normal-case" style={{ color: 'var(--text-muted)' }}>(optional)</span>
            </h2>
            <p className="text-[10px] -mt-1 mb-1" style={{ color: 'var(--text-muted)' }}>
              Use your t:connect login — the same credentials you use for source.tandemdiabetes.com.
            </p>
            <div>
              <label className="block text-xs mb-1" style={{ color: 'var(--text-muted)' }}>Email</label>
              <input type="text" value={tandemEmail} onChange={e => setTandemEmail(e.target.value)} style={inputStyle} placeholder="your@email.com" />
            </div>
            <div>
              <label className="block text-xs mb-1" style={{ color: 'var(--text-muted)' }}>Password</label>
              <input type="password" value={tandemPass} onChange={e => setTandemPass(e.target.value)} style={inputStyle} placeholder="••••••••" />
            </div>
          </div>
        </div>

        <button type="submit" disabled={isConnecting || !dexUser || !dexPass}
          className="w-full mt-6 py-3 rounded-lg font-medium text-white transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
          style={{ background: 'var(--accent)', fontFamily: 'var(--font-body)' }}>
          {isConnecting ? (
            <span className="flex items-center justify-center gap-2">
              <div className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
              Connecting...
            </span>
          ) : 'Connect'}
        </button>

        <p className="text-xs text-center mt-3" style={{ color: 'var(--text-muted)' }}>
          Credentials stored in OS keychain. Not sent to any third party.
        </p>
      </form>
    </div>
  );
}