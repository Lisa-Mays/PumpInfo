import { describe, expect, it } from 'vitest';
import { parseHealth } from './health';

describe('parseHealth', () => {
  it('reads accounts, demo and the check schedule', () => {
    const h = parseHealth({
      status: 'ok', demo: false, demoForced: false, dexcom: true, tandem: true,
      saved_creds: { dexcom: true, tandem: true },
      rejected: { dexcom: false, tandem: true },
      accounts: {
        tandem: { email: 'e@x', region: 'EU', needsSignIn: true },
        dexcom: { username: 'u', region: 'ous', needsSignIn: false },
      },
      updates: { lastCheckAt: '2026-10-16T10:00:00+00:00', nextCheckAt: '2026-10-16T10:05:00+00:00', paused: false,
        uploadIntervalMinutes: 5, uploadRhythmLearning: false },
    });
    expect(h.known).toBe(true);
    expect(h.tandemAccount).toEqual({ email: 'e@x', region: 'EU', needsSignIn: true });
    expect(h.dexcomAccount?.username).toBe('u');
    expect(h.rejected.tandem).toBe(true);
    expect(h.updates.nextCheckAt?.toISOString()).toBe('2026-10-16T10:05:00.000Z');
    expect(h.updates.uploadIntervalMinutes).toBe(5);
  });

  it('treats an older backend\'s answer as nothing signed in', () => {
    const h = parseHealth({ status: 'ok', demo: true, saved_creds: { dexcom: true } });
    expect(h.demo).toBe(true);
    expect(h.tandemAccount).toBeNull();
    expect(h.dexcomSaved).toBe(true);
    expect(h.updates.nextCheckAt).toBeNull();
  });

  it('survives junk', () => {
    expect(parseHealth(null).known).toBe(true);
    expect(parseHealth({ accounts: 'x', updates: [], rejected: 3 }).tandemAccount).toBeNull();
  });
});
