import type { HealthInfo } from '../hooks/health';
import { formatTimestamp } from './glucose';

/** what the uploads themselves show, so the user can see whether linking sugarmate worked */
export function uploadRhythmText(health: HealthInfo): string {
  if (health.demo) return 'Every 5 minutes (demo)';
  const u = health.updates;
  if (u.uploadRhythmLearning || u.uploadIntervalMinutes == null) return 'Not known yet';
  if (u.uploadIntervalMinutes >= 45) return 'About once an hour';
  const m = Math.max(1, Math.round(u.uploadIntervalMinutes));
  return m === 1 ? 'Around every minute' : `Around every ${m} minutes`;
}

/** when tandem will next be checked, or why it won't be */
export function nextCheckText(health: HealthInfo, tandemConnected: boolean): string {
  if (health.demo) return 'Paused in Demo Mode';
  if (!tandemConnected && !health.tandem) return 'Not signed in';
  const u = health.updates;
  if (u.stopped || health.rejected.tandem) return 'Stopped until you sign in to Tandem again';
  if (u.paused) return 'Paused after repeated failures; resumes by itself';
  return u.nextCheckAt ? formatTimestamp(u.nextCheckAt) : 'Not scheduled yet';
}
