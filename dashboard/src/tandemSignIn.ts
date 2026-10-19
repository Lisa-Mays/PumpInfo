import { invoke, isTauri } from '@tauri-apps/api/core';

/** what the backend hands out to start a sign-in on tandem's own page */
export interface SignInFlow {
  region: 'US' | 'EU';
  state: string;
  authorizeUrl: string;
  redirectUri: string;
  loginPage: string;
  sourceHost: string;
  errorHosts: string[];
  cookieUrls: string[];
  countryCookie: { name: string; value: string; domain: string };
}

export type SignInOutcome =
  | { kind: 'complete'; code: string; state: string; cookies: Record<string, { name: string; value: string }[]> }
  | { kind: 'failed'; error: string; description?: string | null }
  | { kind: 'cancelled' };

/** opens tandem's sign-in page in its own window and waits for it to finish.
 *  the password goes only to tandem; this gets the code and tandem's session cookies */
export async function runTandemSignIn(flow: SignInFlow): Promise<SignInOutcome> {
  if (!isTauri()) {
    return { kind: 'failed', error: 'unavailable', description: 'Signing in to Tandem needs the PumpDash app.' };
  }
  return invoke<SignInOutcome>('tandem_sign_in', { request: flow });
}

/** words for a failed sign-in */
export function signInFailureText(outcome: { error: string; description?: string | null }): string {
  if (outcome.error === 'access_denied') return 'Sign-in was cancelled on Tandem\'s page.';
  if (outcome.error === 'unavailable') return outcome.description ?? 'Tandem sign-in is not available here.';
  return outcome.description || `Tandem could not sign you in (${outcome.error}). Try again.`;
}
