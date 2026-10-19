export const API_URL = 'http://127.0.0.1:8765';
export const WS_URL = 'ws://127.0.0.1:8765/ws';

/** a cgm reading older than this is stale: two missed 5-minute samples plus slack */
export const STALE_READING_MS = 12 * 60 * 1000;

/** the pump uploads about every 5 min (sugarmate with tandem as its data
 *  source). the backend reports the learned rhythm once it knows it */
export const DEFAULT_UPLOAD_INTERVAL_MIN = 5;

/** the longest interval the limits follow: a pump uploading about once an
 *  hour on its own, without sugarmate. the backend judges which rhythm the
 *  pump is on and sends it as uploadIntervalMinutes */
export const MAX_UPLOAD_INTERVAL_MIN = 120;

/** the upload interval the pump limits are judged by: the one the backend
 *  sends, else DEFAULT_UPLOAD_INTERVAL_MIN (the demo, or an older backend) */
export function expectedUploadIntervalMin(intervalMin?: number): number {
  return intervalMin != null && intervalMin > 0
    ? Math.min(intervalMin, MAX_UPLOAD_INTERVAL_MIN) : DEFAULT_UPLOAD_INTERVAL_MIN;
}

/** pump values older than this are dimmed: one upload interval plus half of
 *  one, at least 15 min of slack. 20 min at 5-minute uploads */
export function pumpDataStaleMs(intervalMin?: number): number {
  const i = expectedUploadIntervalMin(intervalMin);
  return (i + Math.max(i / 2, 15)) * 60 * 1000;
}

/** pump data age tiers: warn past two upload intervals (10 min, when iob and
 *  insulin remaining turn into estimates), danger past four (20 min, when
 *  pump values dim) */
export function uploadOverdueMs(intervalMin?: number): { warn: number; danger: number } {
  const i = expectedUploadIntervalMin(intervalMin);
  return { warn: 2 * i * 60 * 1000, danger: 4 * i * 60 * 1000 };
}

/** tandem uploads missed in a row before the top bar says so */
export const MISSED_UPLOADS_FOR_ALERT = 2;
/** how late an upload may land past its interval before it counts as missed */
export const UPLOAD_LATE_SLACK_MIN = 2;

/** no new tandem upload for this long means more than MISSED_UPLOADS_FOR_ALERT
 *  were missed in a row: 17 min at 5-minute uploads */
export function tandemMissedAfterMs(intervalMin?: number): number {
  return (expectedUploadIntervalMin(intervalMin) * (MISSED_UPLOADS_FOR_ALERT + 1) + UPLOAD_LATE_SLACK_MIN) * 60 * 1000;
}

/** glucose history kept in memory: the 24h the stats use, plus a margin */
export const HISTORY_KEEP_MS = 25 * 60 * 60 * 1000;

/** the version of the not-for-medical-use notice. raise it after a
 *  substantive change to its wording to ask everyone to agree again */
export const NOTICE_VERSION = 1;

/** the demo account on the sign-in step: opens demo mode, never contacts tandem */
export const DEMO_USERNAME = 'demo';
export const DEMO_PASSWORD = 'demo';

export function isDemoAccount(username: string, password: string): boolean {
  return username.trim().toLowerCase() === DEMO_USERNAME && password === DEMO_PASSWORD;
}

/** the pages the app opens in the browser; the shell refuses any other */
export const LINKS = {
  privacy: 'https://pumpdash.app/privacy',
  terms: 'https://pumpdash.app/terms',
  support: 'https://pumpdash.app/support',
  sugarmateIphone: 'https://apps.apple.com/app/id1111093108',
  sugarmateAndroid: 'https://play.google.com/store/apps/details?id=com.tandemdiabetes.sugarmate',
  sugarmateHelp: 'https://help.sugarmate.io/collections/2658795-getting-started',
} as const;

export const APP_VERSION: string = __APP_VERSION__;

/** site-change intervals settings offers, in days */
export const SITE_DAY_CHOICES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
/** sensor lives settings offers, in days: dexcom g7 (10) and g7 15 day */
export const SENSOR_DAY_CHOICES = [10, 15] as const;
export type SensorDays = typeof SENSOR_DAY_CHOICES[number];
/** after a sensor's life ends it keeps reading for this grace period */
export const SENSOR_GRACE_HOURS = 12;
