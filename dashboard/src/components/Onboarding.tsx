// first run, as on the phone: Welcome, the not-for-medical-use notice the
// user must agree to, how often PumpDash updates (and how Sugarmate makes it
// faster), then Tandem Source sign-in on Tandem's own page. After the first
// sign-in the optional Dexcom step follows (ConnectDexcom). Signing out
// returns to the sign-in step; delete all data returns to Welcome.

import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import type { Backend } from '../hooks/useBackend';
import { useSettings, type TandemRegion } from '../hooks/useSettings';
import type { DexcomCredentials } from '../types/glucose';
import { LINKS, NOTICE_VERSION, isDemoAccount } from '../config';
import { openLink } from '../links';
import { Dialog, ErrorBanner, PolicyLinks, PrimaryButton, Row, Segmented, Switch, TextButton } from './ui';
import { helperStyle, inputStyle, labelStyle } from './styles';

const STEPS = 4;

interface Props {
  backend: Backend;
  initialStep: number;
  /** signed in (or the demo opened): on to the dashboard */
  onFinish: () => void;
  /** shown on the sign-in step, e.g. a problem left over from signing out */
  notice?: string | null;
}

// --- icons (inline, so the csp stays local) ---

function Icon({ d, size = 22, color = 'var(--accent)' }: { d: string; size?: number; color?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={d} />
    </svg>
  );
}

const ICONS = {
  glance: 'M3 12h4l3-8 4 16 3-8h4',
  day: 'M8 2v4M16 2v4M3 10h18M5 4h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z',
  lock: 'M7 11V7a5 5 0 0 1 10 0v4M5 11h14v10H5z',
  computer: 'M3 4h18v12H3zM8 20h8M12 16v4',
  refresh: 'M21 12a9 9 0 1 1-3-6.7L21 8M21 3v5h-5',
  warning: 'M12 3l10 18H2zM12 10v5M12 18h.01',
  person: 'M20 21a8 8 0 0 0-16 0M12 13a5 5 0 1 0 0-10 5 5 0 0 0 0 10z',
  gear: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1A1.7 1.7 0 0 0 4.6 9a1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z',
  back: 'M15 18l-6-6 6-6',
  play: 'M5 3l14 9-14 9z',
};

// --- layout ---

function StepDots({ current }: { current: number }) {
  return (
    <div className="flex items-center gap-2" role="img" aria-label={`Step ${current + 1} of ${STEPS}`}>
      {Array.from({ length: STEPS }, (_, i) => (
        <span key={i} className="rounded-full transition-all" style={{
          height: 8, width: i === current ? 20 : 8,
          background: i === current ? 'var(--accent)' : 'color-mix(in srgb, var(--text-muted) 45%, transparent)',
        }} />
      ))}
    </div>
  );
}

function HeaderButton({ label, d, onClick }: { label: string; d: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} aria-label={label} title={label}
      className="flex items-center justify-center rounded-lg bg-transparent border-none cursor-pointer"
      style={{ width: 36, height: 36, color: 'var(--text-secondary)' }}>
      <Icon d={d} size={18} color="currentColor" />
    </button>
  );
}

function Title({ children }: { children: ReactNode }) {
  return (
    <h1 className="font-bold leading-tight" style={{ fontSize: 'clamp(22px, 4.2vh, 30px)', color: 'var(--text-primary)', fontFamily: 'var(--font-display)', margin: 0 }}>
      {children}
    </h1>
  );
}

function Lead({ children }: { children: ReactNode }) {
  return <p className="leading-relaxed" style={{ color: 'var(--text-secondary)', fontSize: 15, margin: 0 }}>{children}</p>;
}

function Feature({ icon, title, detail }: { icon: string; title: string; detail: string }) {
  return (
    <div className="flex items-start gap-3">
      <div className="flex-shrink-0 pt-0.5"><Icon d={icon} /></div>
      <div className="flex flex-col gap-0.5">
        <span className="text-[14px] font-semibold" style={{ color: 'var(--text-primary)' }}>{title}</span>
        <span className="text-[13px] leading-snug" style={{ color: 'var(--text-secondary)' }}>{detail}</span>
      </div>
    </div>
  );
}

function NoticePoint({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-start gap-2.5">
      <span className="rounded-full flex-shrink-0" style={{ width: 6, height: 6, marginTop: 8, background: 'var(--text-secondary)' }} />
      <span className="text-[14px] leading-snug" style={{ color: 'var(--text-primary)' }}>{children}</span>
    </div>
  );
}

function NumberedStep({ n, title, detail }: { n: number; title: string; detail: string }) {
  return (
    <div className="flex items-start gap-3">
      <span className="flex items-center justify-center rounded-full flex-shrink-0 text-[13px] font-semibold tabular-nums"
        style={{ width: 28, height: 28, background: 'var(--pill-accent-bg)', border: '1px solid var(--pill-accent-border)', color: 'var(--accent)' }}>
        {n}
      </span>
      <div className="flex flex-col gap-0.5">
        <span className="text-[14px] font-semibold" style={{ color: 'var(--text-primary)' }}>{title}</span>
        <span className="text-[13px] leading-snug" style={{ color: 'var(--text-secondary)' }}>{detail}</span>
      </div>
    </div>
  );
}

/** one step: header, two columns of content that scroll in a short window, the main button pinned below */
function StepPage({ header, intro, body, button, buttonNote, secondary }: {
  header: ReactNode; intro: ReactNode; body: ReactNode; button: ReactNode; buttonNote?: string; secondary?: ReactNode;
}) {
  return (
    <div className="flex flex-col h-full">
      {header}
      <div className="flex-1 min-h-0 overflow-y-auto flex flex-col" style={{ padding: '4px 24px 12px' }}>
        {/* centred when the window has room, scrolling from the top when it hasn't */}
        <div key="content" className="wizard-step-in mx-auto my-auto grid gap-x-10 gap-y-5 w-full"
          style={{ maxWidth: 960, gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', alignItems: 'start' }}>
          <div className="flex flex-col gap-4">{intro}</div>
          <div className="flex flex-col gap-4">{body}</div>
        </div>
      </div>
      <div className="mx-auto w-full flex flex-col items-center gap-1" style={{ maxWidth: 560, padding: '8px 24px 14px' }}>
        {buttonNote && <p className="text-center text-[12px] leading-snug" style={{ ...helperStyle, margin: '0 0 4px' }}>{buttonNote}</p>}
        {button}
        {secondary}
      </div>
    </div>
  );
}

// --- the steps ---

export function Onboarding({ backend, initialStep, onFinish, notice }: Props) {
  const { settings, update } = useSettings();
  const agreedBefore = settings.noticeAgreedVersion >= NOTICE_VERSION;
  const [step, setStep] = useState(() => Math.min(Math.max(initialStep, 0), STEPS - 1));
  const [ticked, setTicked] = useState(agreedBefore);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(notice ?? null);
  const [demoOpen, setDemoOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const tandemReady = backend.health.demo || backend.health.tandemSaved || backend.tandemConnected;

  const agree = () => {
    update({ noticeAgreedVersion: NOTICE_VERSION, noticeAgreedAt: new Date().toISOString() });
    setStep(2);
  };

  // already signed in (a login kept from before): the updates step finishes setup
  const afterUpdates = () => (tandemReady && !backend.health.rejected.tandem ? onFinish() : setStep(3));

  const signIn = async () => {
    setBusy(true);
    setProblem(null);
    const result = await backend.signInTandem(settings.tandemRegion);
    setBusy(false);
    if (result.ok) onFinish();
    else if (!result.cancelled) setProblem(result.error ?? 'Could not sign in to Tandem.');
  };

  const main = (): { label: string; run: () => void; enabled: boolean } => {
    if (step === 0) return { label: 'Get started', run: () => setStep(1), enabled: true };
    if (step === 1) return { label: 'Agree and continue', run: agree, enabled: ticked };
    if (step === 2) return { label: 'Continue', run: afterUpdates, enabled: true };
    return { label: busy ? 'Waiting for Tandem\'s sign-in window…' : 'Sign in with Tandem Source™', run: signIn, enabled: !busy };
  };
  const action = main();

  // Enter takes the main button, Escape goes back, outside dialogs and fields
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (demoOpen || settingsOpen) return;
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || tag === 'BUTTON') return;
      if (e.key === 'Enter' && action.enabled) action.run();
      if (e.key === 'Escape' && step > 0 && !busy) setStep(s => s - 1);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  });

  const header = (
    <div className="flex items-center justify-between" style={{ height: 48, padding: '0 12px', flexShrink: 0 }}>
      <div style={{ width: 36 }}>
        {step > 0 && !busy && <HeaderButton label="Back" d={ICONS.back} onClick={() => setStep(s => s - 1)} />}
      </div>
      <StepDots current={step} />
      <div style={{ width: 36 }}>
        {step === 3 && !busy && <HeaderButton label="Settings" d={ICONS.gear} onClick={() => setSettingsOpen(true)} />}
      </div>
    </div>
  );

  const button = <PrimaryButton onClick={action.run} disabled={!action.enabled} busy={busy}>{action.label}</PrimaryButton>;

  let page: ReactNode;
  if (step === 0) {
    page = (
      <StepPage header={header} button={button}
        intro={<>
          <Title>Welcome to PumpDash</Title>
          <Lead>Caring for someone with diabetes means keeping track of a lot. PumpDash brings the pump and glucose information you check most into one place, so you can see how things are going at a glance.</Lead>
        </>}
        body={<>
          <Feature icon={ICONS.glance} title="Everything at a glance" detail="Glucose and its trend, insulin on board, reservoir, battery, and site and sensor age on one screen." />
          <Feature icon={ICONS.day} title="The day so far" detail="Boluses, carbs, basal and site changes on the chart, so it is easy to see what happened when." />
          <Feature icon={ICONS.lock} title="Private by design" detail="Your data stays on this computer. PumpDash has no servers and no accounts of its own." />
        </>} />
    );
  } else if (step === 1) {
    page = (
      <StepPage header={header} button={button}
        intro={<>
          <div className="flex items-center gap-3">
            <span className="flex items-center justify-center rounded-2xl flex-shrink-0" style={{
              width: 52, height: 52, background: 'color-mix(in srgb, var(--status-warn) 14%, transparent)',
              border: '1px solid color-mix(in srgb, var(--status-warn) 35%, transparent)',
            }}>
              <Icon d={ICONS.warning} size={26} color="var(--status-warn)" />
            </span>
            <Title>Not for medical use</Title>
          </div>
          <Lead>PumpDash shows a copy of information from Tandem Source to help you keep an eye on things. It is not a medical device and has not been reviewed or approved by the FDA or by Tandem Diabetes Care.</Lead>
          <PolicyLinks />
        </>}
        body={<>
          <NoticePoint>Values can be delayed, missing or estimated, and may not match the pump.</NoticePoint>
          <NoticePoint>Never use PumpDash to decide on insulin doses, treatment or any other medical decision.</NoticePoint>
          <NoticePoint>Always check the pump or CGM itself, and follow the advice of a healthcare professional.</NoticePoint>
          <NoticePoint>In an emergency, call your local emergency number.</NoticePoint>
          <label className="flex items-start gap-3 rounded-2xl cursor-pointer" style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', padding: 12 }}>
            <input type="checkbox" checked={ticked} onChange={e => setTicked(e.target.checked)} autoFocus
              style={{ width: 18, height: 18, marginTop: 2, accentColor: 'var(--accent)', flexShrink: 0 }} />
            <span className="text-[14px] leading-snug" style={{ color: 'var(--text-primary)' }}>
              I understand PumpDash is not a medical device, and I agree not to rely on it for medical purposes or treatment decisions.
            </span>
          </label>
        </>} />
    );
  } else if (step === 2) {
    page = (
      <StepPage header={header} button={button}
        buttonNote="Press Continue after you've linked Tandem Source in the Sugarmate app to finish setting up PumpDash."
        intro={<>
          <Title>How often PumpDash updates</Title>
          <Lead>PumpDash shows the data your pump uploads to Tandem Source. On its own, a Tandem pump uploads about once an hour, so PumpDash updates roughly hourly.</Lead>
          <p className="text-[12px] leading-snug" style={{ ...helperStyle, margin: 0 }}>
            PumpDash checks for new data around every 5 minutes. Without Sugarmate linked, the pump uploads only about once an hour, so the pump data's age will often show in red to reflect the stale data. Settings › Updates has these links too.
          </p>
        </>}
        body={<>
          <span className="text-[12px] font-semibold uppercase tracking-[0.08em]" style={{ color: 'var(--text-muted)' }}>To get faster updates</span>
          <NumberedStep n={1} title="Install Sugarmate" detail="On the phone paired with the pump, get Sugarmate by Tandem from the App Store or Google Play and sign in." />
          <NumberedStep n={2} title="Link Tandem Source" detail="In Sugarmate, link your Tandem Source account." />
          <NumberedStep n={3} title="Updates around every 5 minutes" detail="Once linked, your pump uploads around every 5 minutes, and PumpDash shows new data just as often. PumpDash doesn't depend on Sugarmate to work; this step is optional if you want faster updates." />
          <div className="flex flex-wrap gap-x-4">
            <TextButton onClick={() => openLink(LINKS.sugarmateIphone)}>Sugarmate for iPhone</TextButton>
            <TextButton onClick={() => openLink(LINKS.sugarmateAndroid)}>Sugarmate for Android</TextButton>
            <TextButton onClick={() => openLink(LINKS.sugarmateHelp)}>How to link it</TextButton>
          </div>
        </>} />
    );
  } else {
    page = (
      <StepPage header={header} button={button}
        secondary={!busy && (
          <TextButton onClick={() => setDemoOpen(true)}>
            <span className="inline-flex items-center gap-1.5"><Icon d={ICONS.play} size={14} />Use a demo account</span>
          </TextButton>
        )}
        intro={<>
          <Title>Connect Tandem Source™</Title>
          <Lead>PumpDash reads the data your Tandem pump uploads to your Tandem Source™ account.</Lead>
          {problem && <ErrorBanner message={problem} />}
          <p className="text-[12px]" style={{ ...helperStyle, margin: 0 }}>
            PumpDash is an independent app. It is not made by or affiliated with Tandem Diabetes Care.
          </p>
          <PolicyLinks />
        </>}
        body={<>
          <Feature icon={ICONS.lock} title="Sign in on Tandem's own page" detail="Tandem's sign-in opens in its own window. Your password goes only to Tandem. PumpDash never sees or stores it." />
          <Feature icon={ICONS.computer} title="Kept on this computer" detail="PumpDash keeps Tandem's sign-in information in this computer's secure credential store so you stay signed in. It and your pump data are sent only to Tandem, never to us." />
          <Feature icon={ICONS.refresh} title="Updates by itself" detail="While PumpDash is open it checks Tandem every few minutes for new uploads." />
          {settings.tandemRegion === 'EU' && (
            <p className="text-[12px]" style={{ ...helperStyle, margin: 0 }}>Signing in to Tandem's European data centre. Change it with the gear above.</p>
          )}
        </>} />
    );
  }

  return (
    <div className="h-screen" style={{ background: 'var(--bg-primary)' }}>
      {page}
      {demoOpen && (
        <DemoAccountDialog
          onClose={() => setDemoOpen(false)}
          onOpen={async () => {
            const result = await backend.setDemo(true);
            if (!result.ok) return result.error ?? 'Demo Mode could not be turned on.';
            setDemoOpen(false);
            onFinish();
            return null;
          }}
        />
      )}
      {settingsOpen && (
        <SignInSettingsDialog
          region={settings.tandemRegion}
          onRegion={r => update({ tandemRegion: r })}
          demo={backend.health.demo}
          demoForced={backend.health.demoForced}
          onDemo={async on => {
            const result = await backend.setDemo(on);
            if (result.ok && on) {
              setSettingsOpen(false);
              onFinish();
            }
          }}
          onClose={() => setSettingsOpen(false)}
        />
      )}
    </div>
  );
}

/** username demo, password demo: opens demo mode's sample data and never contacts tandem */
function DemoAccountDialog({ onClose, onOpen }: { onClose: () => void; onOpen: () => Promise<string | null> }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [failed, setFailed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!username || !password || busy) return;
    if (!isDemoAccount(username, password)) {
      setFailed(true);
      return;
    }
    setBusy(true);
    setError(await onOpen());
    setBusy(false);
  };
  return (
    <Dialog title="Demo account" onClose={onClose}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <div>
          <label htmlFor="demo-user" style={labelStyle}>Username</label>
          <input id="demo-user" value={username} onChange={e => { setUsername(e.target.value); setFailed(false); }}
            autoFocus autoComplete="off" spellCheck={false} style={inputStyle} />
        </div>
        <div>
          <label htmlFor="demo-pass" style={labelStyle}>Password</label>
          <input id="demo-pass" type="password" value={password} onChange={e => { setPassword(e.target.value); setFailed(false); }}
            autoComplete="off" style={inputStyle} />
        </div>
        <p className="text-[12px] leading-snug" style={{ margin: 0, color: failed ? 'var(--status-danger)' : 'var(--text-muted)' }}>
          {failed
            ? 'That is not the demo account. The username is demo and the password is demo.'
            : 'The demo account shows made-up sample data that updates every 5 minutes, so you can see how PumpDash works without a pump. Username: demo, password: demo. Turn it off any time in Settings.'}
        </p>
        {error && <ErrorBanner message={error} />}
        <div className="flex gap-3 justify-end">
          <TextButton onClick={onClose} color="var(--text-secondary)">Cancel</TextButton>
          <div style={{ width: 140 }}>
            <PrimaryButton type="submit" disabled={!username || !password} busy={busy}>Open demo</PrimaryButton>
          </div>
        </div>
      </form>
    </Dialog>
  );
}

/** the sign-in step's settings: tandem's region and demo mode, as on the phone */
function SignInSettingsDialog({ region, onRegion, demo, demoForced, onDemo, onClose }: {
  region: TandemRegion; onRegion: (r: TandemRegion) => void;
  demo: boolean; demoForced: boolean; onDemo: (on: boolean) => void; onClose: () => void;
}) {
  return (
    <Dialog title="Settings" onClose={onClose}>
      <div className="flex flex-col">
        <Row label="Tandem region" hint="The data centre your Tandem Source account is in.">
          <Segmented label="Tandem region" value={region} onChange={onRegion}
            options={[{ value: 'US', label: 'US & Canada' }, { value: 'EU', label: 'Europe' }]} />
        </Row>
        <Row label="Demo Mode" hint="Sample data, so PumpDash can be explored without a pump.">
          <Switch label="Demo Mode" checked={demo} disabled={demoForced} onChange={onDemo} tint="var(--demo)" />
        </Row>
        <div className="pt-3"><PolicyLinks /></div>
        <div className="flex justify-end pt-2"><TextButton onClick={onClose}>Done</TextButton></div>
      </div>
    </Dialog>
  );
}

// --- dexcom ---

const DEXCOM_REGIONS: { value: DexcomCredentials['region']; label: string }[] = [
  { value: 'us', label: 'United States' },
  { value: 'ous', label: 'Outside the US' },
  { value: 'jp', label: 'Japan' },
];

/** dexcom share sign-in: dexcom has no sign-in page of its own, so this
 *  form it is. used by the dexcom step and by settings */
export function DexcomForm({ onConnect, onDone, submitLabel = 'Sign in to Dexcom' }: {
  onConnect: (creds: DexcomCredentials) => Promise<{ ok: boolean; error?: string }>;
  onDone: () => void;
  submitLabel?: string;
}) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [region, setRegion] = useState<DexcomCredentials['region']>('us');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!username || !password || busy) return;
    setBusy(true);
    setError(null);
    const result = await onConnect({ username, password, region });
    setBusy(false);
    if (result.ok) onDone();
    else setError(result.error ?? 'Could not connect to Dexcom.');
  };
  return (
    <form onSubmit={submit} className="flex flex-col gap-3">
      {error && <ErrorBanner message={error} />}
      <div>
        <label htmlFor="dexcom-user" style={labelStyle}>Username or email</label>
        <input id="dexcom-user" value={username} onChange={e => setUsername(e.target.value)} autoFocus
          autoComplete="username" spellCheck={false} disabled={busy} style={inputStyle} />
      </div>
      <div>
        <label htmlFor="dexcom-pass" style={labelStyle}>Password</label>
        <input id="dexcom-pass" type="password" value={password} onChange={e => setPassword(e.target.value)}
          autoComplete="current-password" disabled={busy} style={inputStyle} />
      </div>
      <div>
        <label htmlFor="dexcom-region" style={labelStyle}>Region</label>
        <select id="dexcom-region" value={region} onChange={e => setRegion(e.target.value as DexcomCredentials['region'])}
          disabled={busy} style={inputStyle}>
          {DEXCOM_REGIONS.map(r => <option key={r.value} value={r.value}>{r.label}</option>)}
        </select>
      </div>
      <PrimaryButton type="submit" disabled={!username || !password} busy={busy}>
        {busy ? 'Verifying with Dexcom…' : submitLabel}
      </PrimaryButton>
    </form>
  );
}

/** after the first tandem sign-in, once: offers dexcom share for fresher glucose. optional */
export function ConnectDexcom({ backend, onDone }: { backend: Backend; onDone: () => void }) {
  const [form, setForm] = useState(false);
  const notNow = <TextButton onClick={onDone}>Not now</TextButton>;
  return (
    <div className="h-screen" style={{ background: 'var(--bg-primary)' }}>
      <StepPage
        header={<div style={{ height: 24, flexShrink: 0 }} />}
        button={form ? notNow : <PrimaryButton onClick={() => setForm(true)} autoFocus>Sign in to Dexcom</PrimaryButton>}
        secondary={form ? undefined : notNow}
        intro={<>
          <Title>Connect Dexcom®</Title>
          <Lead>With Dexcom Share™ enabled, glucose readings update every 5 minutes. If left disabled, readings from the pump can sometimes be up to 10 minutes old.</Lead>
          <p className="text-[12px]" style={{ ...helperStyle, margin: 0 }}>
            PumpDash is an independent app. It is not affiliated with, endorsed by or sponsored by Dexcom, Inc.
          </p>
          <PolicyLinks />
        </>}
        body={form ? (
          <DexcomForm onConnect={backend.connectDexcom} onDone={onDone} />
        ) : (<>
          <Feature icon={ICONS.person} title="The sensor wearer's account" detail="Sign in with the Dexcom account the sensor is linked to, not a follower account. In the Dexcom app, Share must be on with at least one follower." />
          <Feature icon={ICONS.computer} title="Kept on this computer" detail="Your Dexcom username and password are stored only in this computer's secure credential store and sent only to Dexcom, never to us." />
          <Feature icon={ICONS.refresh} title="The pump stays the backup" detail="If Dexcom is unavailable, PumpDash shows the readings your pump uploads to Tandem Source™." />
        </>)} />
    </div>
  );
}
