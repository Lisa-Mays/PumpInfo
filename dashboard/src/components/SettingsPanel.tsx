// settings over the whole window, in the phone app's sections plus the
// desktop's own display options. about the numbers and acknowledgments open
// inside it

import { useState, type ReactNode } from 'react';
import type { Backend } from '../hooks/useBackend';
import { useSettings, type Settings } from '../hooks/useSettings';
import { useTheme } from '../themes/ThemeContext';
import { THEMES, THEME_ORDER, type ThemeId } from '../themes/definitions';
import { APP_VERSION, LINKS, SENSOR_DAY_CHOICES, SITE_DAY_CHOICES, type SensorDays } from '../config';
import { openLink } from '../links';
import { traySupported } from '../tray';
import { formatTimestamp } from '../utils/glucose';
import { nextCheckText, uploadRhythmText } from '../utils/updates';
import { ABOUT_THE_NUMBERS, ACKNOWLEDGMENTS, ACKNOWLEDGMENTS_TITLE, CREDITS } from '../content';
import { DexcomForm } from './Onboarding';
import { ActionRow, Dialog, ErrorBanner, PrimaryButton, Row, Section, Segmented, Switch, TextButton } from './ui';

type Page = 'main' | 'about' | 'thanks';

interface Props {
  backend: Backend;
  onClose: () => void;
  onShowHealth: () => void;
  onSignInTandem: () => void;
  /** signed out of tandem: back to the sign-in step */
  onSignedOutTandem: () => void;
  /** everything deleted (problem: what could not be): back to a new install */
  onDeleted: (problem: string | null) => void;
}

const OVERLAY_OPTIONS = [
  ['basal', 'Basal rate'],
  ['boluses', 'Food boluses'],
  ['corrections', 'Corrections'],  // manual and auto
  ['suspends', 'Suspends'],
  ['siteChanges', 'Site changes'],
] as const;

function days(n: number): string {
  return n === 1 ? '1 day' : `${n} days`;
}

function selectStyle() {
  return {
    padding: '4px 8px', background: 'var(--pill-bg)', border: '1px solid var(--pill-border)',
    color: 'var(--text-primary)', borderRadius: 8, fontSize: 13, fontFamily: 'var(--font-body)',
  } as const;
}

export function SettingsPanel({ backend, onClose, onShowHealth, onSignInTandem, onSignedOutTandem, onDeleted }: Props) {
  const { settings, update, resetAll } = useSettings(backend.pumpStatus.siteChangeDays);
  const { themeId, setTheme } = useTheme();
  const [page, setPage] = useState<Page>('main');
  const [dexcomOpen, setDexcomOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const { health } = backend;
  const demo = health.demo;
  const tandem = health.tandemAccount;
  const dexcom = health.dexcomAccount;

  const run = async (name: string, action: () => Promise<{ ok: boolean; error?: string }>, after?: () => void) => {
    setBusy(name);
    setProblem(null);
    const result = await action();
    setBusy(null);
    if (!result.ok) setProblem(result.error ?? 'That did not work. Try again.');
    else after?.();
  };

  const doDelete = async () => {
    setDeleting(true);
    const result = await backend.deleteAllData();
    setDeleting(false);
    setConfirmDelete(false);
    if (!result.ok && !result.partial) {
      // nothing was deleted (the background service didn't answer): settings stay too
      setProblem(result.error ?? 'Nothing could be deleted. Try again.');
      return;
    }
    resetAll();
    onDeleted(result.ok ? null : result.error ?? 'Not everything could be deleted.');
  };

  const header = (title: string, back?: () => void) => (
    <div className="flex items-center justify-between" style={{ height: 48, padding: '0 16px', borderBottom: '1px solid var(--border)', flexShrink: 0 }}>
      <div style={{ width: 80 }}>
        {back && <TextButton onClick={back}>‹ Settings</TextButton>}
      </div>
      <h1 className="text-[16px] font-semibold" style={{ color: 'var(--text-primary)', margin: 0 }}>{title}</h1>
      <div style={{ width: 80 }} className="flex justify-end">
        <TextButton onClick={onClose}>Done</TextButton>
      </div>
    </div>
  );

  let content: ReactNode;
  if (page === 'about') {
    content = (
      <>
        {header('About the numbers', () => setPage('main'))}
        <div className="flex-1 overflow-y-auto" style={{ padding: '16px 24px' }}>
          <div className="mx-auto" style={{ maxWidth: 1100, columnWidth: 420, columnGap: 24 }}>
            {ABOUT_THE_NUMBERS.map(s => (
              <section key={s.title} className="mb-4" style={{ breakInside: 'avoid' }}>
                <h2 className="text-[14px] font-semibold mb-1" style={{ color: 'var(--text-primary)' }}>{s.title}</h2>
                <p className="text-[13px] leading-relaxed" style={{ color: 'var(--text-secondary)', margin: 0 }}>{s.body}</p>
              </section>
            ))}
          </div>
        </div>
      </>
    );
  } else if (page === 'thanks') {
    content = (
      <>
        {header('Acknowledgments', () => setPage('main'))}
        <div className="flex-1 overflow-y-auto" style={{ padding: '16px 24px' }}>
          <div className="mx-auto flex flex-col gap-3" style={{ maxWidth: 640 }}>
            <h2 className="text-[18px] font-semibold" style={{ color: 'var(--text-primary)', margin: 0 }}>{ACKNOWLEDGMENTS_TITLE}</h2>
            {ACKNOWLEDGMENTS.map(p => (
              <p key={p} className="text-[14px] leading-relaxed" style={{ color: 'var(--text-secondary)', margin: 0 }}>{p}</p>
            ))}
            {CREDITS.map(c => (
              <div key={c.title} className="mt-2">
                <h3 className="text-[13px] font-semibold uppercase tracking-[0.08em]" style={{ color: 'var(--text-muted)', margin: '0 0 4px' }}>{c.title}</h3>
                <p className="text-[13px] leading-relaxed" style={{ color: 'var(--text-secondary)', margin: 0 }}>{c.body}</p>
              </div>
            ))}
          </div>
        </div>
      </>
    );
  } else {
    content = (
      <>
        {header('Settings')}
        <div className="flex-1 overflow-y-auto" style={{ padding: '14px 20px' }}>
          {problem && <div className="mx-auto mb-3" style={{ maxWidth: 1100 }}><ErrorBanner message={problem} /></div>}
          <div className="mx-auto" style={{ maxWidth: 1100, columnWidth: 340, columnGap: 20 }}>
            <Section title="Tandem" footer={demo ? 'Account changes are paused while Demo Mode is on.' : 'You sign in on Tandem\'s own page; PumpDash never sees your password.'}>
              {tandem ? (<>
                <Row label="Signed in as">{demo ? 'Hidden in Demo Mode' : tandem.email ?? 'Tandem account'}</Row>
                {tandem.needsSignIn && !demo && (<>
                  <Row label={<span style={{ color: 'var(--status-danger)' }}>Tandem ended the sign-in session.</span>} />
                  <ActionRow onClick={onSignInTandem}>Sign in again</ActionRow>
                </>)}
                <ActionRow color="var(--status-danger)" disabled={demo || busy === 'tandem'}
                  onClick={() => run('tandem', backend.signOutTandem, onSignedOutTandem)}>
                  {busy === 'tandem' ? 'Signing out…' : 'Sign out'}
                </ActionRow>
              </>) : (
                <ActionRow onClick={onSignInTandem} disabled={demo}>Sign in with Tandem</ActionRow>
              )}
              <Row label="Region" hint={tandem && tandem.region !== settings.tandemRegion ? `Signed in to ${tandem.region === 'EU' ? 'Europe' : 'US & Canada'}; the region applies at the next sign-in.` : undefined}>
                <Segmented label="Tandem region" value={settings.tandemRegion} disabled={demo}
                  onChange={r => update({ tandemRegion: r })}
                  options={[{ value: 'US', label: 'US & Canada' }, { value: 'EU', label: 'Europe' }]} />
              </Row>
            </Section>

            <Section title="Dexcom" footer="Optional. Through Tandem Source alone, glucose can be about 10 minutes behind; Dexcom Share brings each reading within about a minute, and the pump's readings stay the backup. Your Dexcom sign-in stays on this computer and is sent only to Dexcom. PumpDash is not affiliated with, endorsed by or sponsored by Dexcom, Inc.">
              {dexcom ? (<>
                <Row label="Signed in as">{demo ? 'Hidden in Demo Mode' : dexcom.username ?? 'Dexcom account'}</Row>
                {dexcom.needsSignIn && !demo && (<>
                  <Row label={<span style={{ color: 'var(--status-danger)' }}>Dexcom refused the saved password.</span>} />
                  <ActionRow onClick={() => setDexcomOpen(true)}>Sign in again</ActionRow>
                </>)}
                <ActionRow color="var(--status-danger)" disabled={demo || busy === 'dexcom'}
                  onClick={() => run('dexcom', backend.signOutDexcom)}>
                  {busy === 'dexcom' ? 'Signing out…' : 'Sign out of Dexcom'}
                </ActionRow>
              </>) : (
                <ActionRow onClick={() => setDexcomOpen(true)} disabled={demo}>Connect Dexcom</ActionRow>
              )}
            </Section>

            <Section title="Display">
              <Row label="Units">
                <Segmented label="Units" value={settings.units} onChange={u => update({ units: u })}
                  options={[{ value: 'mgdl', label: 'mg/dL' }, { value: 'mmol', label: 'mmol/L' }]} />
              </Row>
              <Row label="Theme">
                <select aria-label="Theme" value={themeId} onChange={e => setTheme(e.target.value as ThemeId)} style={selectStyle()}>
                  {THEME_ORDER.map(id => <option key={id} value={id}>{THEMES[id].name}</option>)}
                </select>
              </Row>
              <Row label="Show Live indicator">
                <Switch label="Show Live indicator" checked={settings.showLiveIndicator} onChange={v => update({ showLiveIndicator: v })} />
              </Row>
              {traySupported && (
                <Row label="Minimize to system tray" hint="Minimizing hides PumpDash from the taskbar; its icon by the clock brings it back.">
                  <Switch label="Minimize to system tray" checked={settings.minimizeToTray} onChange={v => update({ minimizeToTray: v })} />
                </Row>
              )}
              <ActionRow onClick={() => { update({ glanceMode: true }); onClose(); }} chevron>Glance mode</ActionRow>
              <div className="py-2.5 flex flex-col gap-1.5">
                <span className="text-[12px] font-medium" style={{ color: 'var(--text-muted)' }}>Chart overlays</span>
                <div className="grid grid-cols-2 gap-x-3 gap-y-1">
                  {OVERLAY_OPTIONS.map(([key, label]) => (
                    <label key={key} className="flex items-center gap-2 text-[13px] cursor-pointer" style={{ color: 'var(--text-primary)' }}>
                      <input type="checkbox" checked={settings.overlays[key]} style={{ accentColor: 'var(--accent)' }}
                        onChange={e => update({ overlays: { ...settings.overlays, [key]: e.target.checked } } as Partial<Settings>)} />
                      {label}
                    </label>
                  ))}
                </div>
              </div>
            </Section>

            <Section title="Consumables" footer="What the bottom bar's Site and Sensor count from. This does not change any reminder on your pump.">
              <Row label="Site shows">
                <Segmented label="Site shows" value={settings.siteDisplay} onChange={v => update({ siteDisplay: v })}
                  options={[{ value: 'last', label: 'Last change' }, { value: 'countdown', label: 'Countdown' }]} />
              </Row>
              <Row label="Site change every">
                <select aria-label="Site change every" value={settings.siteIntervalDays} style={selectStyle()}
                  onChange={e => update({ siteIntervalDays: Number(e.target.value) })}>
                  {SITE_DAY_CHOICES.map(d => <option key={d} value={d}>{days(d)}</option>)}
                </select>
              </Row>
              <Row label="Sensor life" hint="Plus a 12-hour grace period.">
                <Segmented label="Sensor life" value={settings.sensorDays} onChange={v => update({ sensorDays: v as SensorDays })}
                  options={SENSOR_DAY_CHOICES.map(d => ({ value: d, label: days(d) }))} />
              </Row>
            </Section>

            <Section title="Demo" footer="Shows sample data so PumpDash can be explored or shown without a pump. While it is on, DEMO is shown on every screen, PumpDash does not contact Tandem or Dexcom, and account changes are paused. Your sign-ins and real data are kept and come back when you turn it off.">
              <Row label="Demo Mode" hint={health.demoForced ? 'On for this run (started with --demo).' : undefined}>
                <Switch label="Demo Mode" checked={demo} tint="var(--demo)" disabled={health.demoForced || busy === 'demo'}
                  onChange={v => run('demo', () => backend.setDemo(v))} />
              </Row>
            </Section>

            <Section title="Updates" footer="With Sugarmate linked to your Tandem Source account, the pump uploads around every 5 minutes; on its own, about once an hour. PumpDash checks Tandem around every 5 minutes while it is running. Pump uploads shows what the uploads themselves show, so you can see whether linking worked.">
              <Row label="Pump uploads">{uploadRhythmText(health)}</Row>
              <Row label="Next check">{nextCheckText(health, backend.tandemConnected)}</Row>
              {health.updates.lastCheckAt && !demo && <Row label="Last check">{formatTimestamp(health.updates.lastCheckAt)}</Row>}
              <ActionRow onClick={() => openLink(LINKS.sugarmateIphone)}>Get Sugarmate for iPhone</ActionRow>
              <ActionRow onClick={() => openLink(LINKS.sugarmateAndroid)}>Get Sugarmate for Android</ActionRow>
              <ActionRow onClick={() => openLink(LINKS.sugarmateHelp)}>How to link Sugarmate to Tandem Source</ActionRow>
            </Section>

            <Section title="Data & privacy" footer="Your Tandem and Dexcom sign-ins and all glucose, insulin and pump data stay on this computer and are sent only to Tandem and Dexcom. Deleting signs you out of both, erases everything stored here and returns PumpDash to its first-run screens.">
              <ActionRow onClick={() => openLink(LINKS.privacy)}>Privacy Policy</ActionRow>
              <ActionRow onClick={() => { onClose(); onShowHealth(); }} chevron>Connection health</ActionRow>
              <ActionRow color="var(--status-danger)" onClick={() => setConfirmDelete(true)}>Delete all data</ActionRow>
            </Section>

            <Section title="About PumpDash">
              <ActionRow onClick={() => setPage('about')} chevron>About the numbers</ActionRow>
              <ActionRow onClick={() => setPage('thanks')} chevron>Acknowledgments</ActionRow>
              <ActionRow onClick={() => openLink(LINKS.terms)}>Terms of Use</ActionRow>
              <ActionRow onClick={() => openLink(LINKS.support)}>Support</ActionRow>
              <Row label="Version">{APP_VERSION}</Row>
              <p className="text-[12px] leading-snug py-2.5" style={{ color: 'var(--text-muted)', margin: 0 }}>
                PumpDash is an independent project, not affiliated with Tandem Diabetes Care or Dexcom. Not a medical device. Never use it to make treatment decisions.
              </p>
            </Section>
          </div>
        </div>
      </>
    );
  }

  return (
    <div className="fixed inset-0 flex flex-col" style={{ zIndex: 70, background: 'var(--bg-primary)' }}>
      {content}
      {dexcomOpen && (
        <Dialog title="Dexcom Share" onClose={() => setDexcomOpen(false)}>
          <p className="text-[13px] leading-snug mb-3" style={{ color: 'var(--text-secondary)', marginTop: 0 }}>
            Sign in with the Dexcom account of the person who wears the sensor, not a Follow or caregiver account. Sharing must be turned on in their Dexcom app.
          </p>
          <DexcomForm onConnect={backend.connectDexcom} onDone={() => setDexcomOpen(false)} />
        </Dialog>
      )}
      {confirmDelete && (
        <Dialog title="Delete all data?" onClose={() => !deleting && setConfirmDelete(false)}>
          <p className="text-[14px] leading-snug" style={{ color: 'var(--text-secondary)', marginTop: 0 }}>
            Signs out of Tandem and Dexcom and erases all stored readings, pump data and settings on this computer. This cannot be undone.
          </p>
          <div className="flex gap-3 justify-end items-center mt-2">
            <TextButton onClick={() => setConfirmDelete(false)} disabled={deleting} color="var(--text-secondary)">Cancel</TextButton>
            <div style={{ width: 180 }}>
              <PrimaryButton danger busy={deleting} onClick={doDelete}>Delete everything</PrimaryButton>
            </div>
          </div>
        </Dialog>
      )}
    </div>
  );
}
