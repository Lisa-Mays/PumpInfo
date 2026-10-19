// the backend's /health answer, read defensively: an older or newer backend
// may leave fields out

import type { SignInRejected } from './useBackend';

export interface TandemAccount {
  email: string | null;
  region: 'US' | 'EU';
  /** tandem ended the sign-in session: only signing in again helps */
  needsSignIn: boolean;
}

export interface DexcomAccount {
  username: string | null;
  region: string;
  /** dexcom refused the saved password */
  needsSignIn: boolean;
}

export interface UpdatesInfo {
  lastCheckAt: Date | null;
  nextCheckAt: Date | null;
  /** too many failed checks in a row; waiting before trying again */
  paused: boolean;
  /** the poller has stopped (tandem needs a new sign-in) */
  stopped: boolean;
  uploadIntervalMinutes: number | null;
  uploadRhythmLearning: boolean;
}

export interface HealthInfo {
  /** false until the backend has answered once */
  known: boolean;
  demo: boolean;
  demoForced: boolean;
  dexcom: boolean;
  tandem: boolean;
  tandemSaved: boolean;
  dexcomSaved: boolean;
  tandemAccount: TandemAccount | null;
  dexcomAccount: DexcomAccount | null;
  rejected: SignInRejected;
  updates: UpdatesInfo;
}

const NO_UPDATES: UpdatesInfo = {
  lastCheckAt: null, nextCheckAt: null, paused: false, stopped: false,
  uploadIntervalMinutes: null, uploadRhythmLearning: false,
};

export const UNKNOWN_HEALTH: HealthInfo = {
  known: false, demo: false, demoForced: false, dexcom: false, tandem: false,
  tandemSaved: false, dexcomSaved: false, tandemAccount: null, dexcomAccount: null,
  rejected: { dexcom: false, tandem: false }, updates: NO_UPDATES,
};

type Raw = Record<string, unknown>;

function obj(v: unknown): Raw | null {
  return v && typeof v === 'object' && !Array.isArray(v) ? v as Raw : null;
}

function str(v: unknown): string | null {
  return typeof v === 'string' && v ? v : null;
}

function when(v: unknown): Date | null {
  const s = str(v);
  if (!s) return null;
  const d = new Date(s);
  return isNaN(d.getTime()) ? null : d;
}

export function parseHealth(raw: unknown): HealthInfo {
  const h = obj(raw) ?? {};
  const saved = obj(h.saved_creds) ?? {};
  const rejected = obj(h.rejected) ?? {};
  const accounts = obj(h.accounts) ?? {};
  const t = obj(accounts.tandem);
  const d = obj(accounts.dexcom);
  const u = obj(h.updates) ?? {};
  return {
    known: true,
    demo: h.demo === true,
    demoForced: h.demoForced === true,
    dexcom: h.dexcom === true,
    tandem: h.tandem === true,
    tandemSaved: saved.tandem === true,
    dexcomSaved: saved.dexcom === true,
    tandemAccount: t ? { email: str(t.email), region: t.region === 'EU' ? 'EU' : 'US', needsSignIn: t.needsSignIn === true } : null,
    dexcomAccount: d ? { username: str(d.username), region: str(d.region) ?? 'us', needsSignIn: d.needsSignIn === true } : null,
    rejected: { dexcom: rejected.dexcom === true, tandem: rejected.tandem === true },
    updates: {
      lastCheckAt: when(u.lastCheckAt),
      nextCheckAt: when(u.nextCheckAt),
      paused: u.paused === true,
      stopped: u.stopped === true,
      uploadIntervalMinutes: typeof u.uploadIntervalMinutes === 'number' ? u.uploadIntervalMinutes : null,
      uploadRhythmLearning: u.uploadRhythmLearning === true,
    },
  };
}
