import { describe, expect, it } from 'vitest';
import { UNKNOWN_HEALTH, type HealthInfo } from '../hooks/health';
import { nextCheckText, uploadRhythmText } from './updates';

function health(patch: Partial<HealthInfo> = {}, updates: Partial<HealthInfo['updates']> = {}): HealthInfo {
  return { ...UNKNOWN_HEALTH, known: true, tandem: true, ...patch, updates: { ...UNKNOWN_HEALTH.updates, ...updates } };
}

describe('updates', () => {
  it('names the upload rhythm the uploads show', () => {
    expect(uploadRhythmText(health({}, { uploadIntervalMinutes: 5.2 }))).toBe('Around every 5 minutes');
    expect(uploadRhythmText(health({}, { uploadIntervalMinutes: 61 }))).toBe('About once an hour');
    expect(uploadRhythmText(health({}, { uploadIntervalMinutes: 60, uploadRhythmLearning: true }))).toBe('Not known yet');
    expect(uploadRhythmText(health({ demo: true }))).toBe('Every 5 minutes (demo)');
  });

  it('says why no check is coming', () => {
    expect(nextCheckText(health({ demo: true }), true)).toBe('Paused in Demo Mode');
    expect(nextCheckText(health({ tandem: false }), false)).toBe('Not signed in');
    expect(nextCheckText(health({ rejected: { dexcom: false, tandem: true } }), true)).toMatch(/sign in to Tandem/);
    expect(nextCheckText(health({}, { paused: true }), true)).toMatch(/Paused/);
    expect(nextCheckText(health(), true)).toBe('Not scheduled yet');
  });
});
