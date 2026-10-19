export interface GlucoseReading {
  value: number;           // mg/dL
  timestamp: Date;
  source: GlucoseSource;   // which feed produced it; dexcom wins on collision
}

export interface GlucoseRange {
  urgentLow: number;   // default 55
  low: number;         // default 70
  high: number;        // default 180
  urgentHigh: number;  // default 250
}

export type GlucoseZone = 'urgentHigh' | 'high' | 'inRange' | 'low' | 'urgentLow';

export type ConnectionStatus = 'connected' | 'connecting' | 'error' | 'disconnected';

// where the current reading came from: dexcom share feed, or the pump's
// own cgm readings (backup used when dexcom is absent or stale)
export type GlucoseSource = 'dexcom' | 'pump';

export interface DexcomCredentials {
  username: string;
  password: string;
  region: 'us' | 'ous' | 'jp';
}

export interface BolusEvent {
  units: number;
  carbs: number | null;    // only the demo reports carbs per bolus
  timestamp: Date;
}

export interface ActiveExtendedBolus {
  units: number;
  timestamp: Date;
}

export type ChartEventType = 'food' | 'correction' | 'autoCorrection' | 'suspend' | 'siteChange';

export interface ChartEventMarker {
  t: Date;
  type: ChartEventType;
  units?: number;
  carbs?: number;
}

export interface BasalPoint {
  t: Date;
  rate: number;  // u/h
}

export interface PumpStatus {
  batteryPercent: number | null;
  insulinRemaining: number | null;
  lastChargeTime: Date | null;
  lastSiteChange: Date | null;
  lastUploadTime: Date | null;
  activeExtendedBolus: ActiveExtendedBolus | null;
  /** when the pump last reported (its newest iob snapshot); estimates run forward from here */
  dataTime: Date | null;
  /** tandem's time of the newest event of any type (cgm and basal every ~5 min, the
   *  iob snapshot only every 10): how current the pump feed is; absent from older backends */
  latestEventTime?: Date;
  /** iob was projected forward from dataTime, not read off the pump */
  iobEstimated: boolean;
  /** insulin remaining was projected forward from dataTime */
  insulinEstimated: boolean;
  highThreshold?: number;  // pump-profile high glucose threshold (mg/dL)
  lowThreshold?: number;   // pump-profile low glucose threshold (mg/dL)
  siteChangeDays?: number; // pump-profile site-change reminder interval (days)
  uploadIntervalMinutes?: number; // upload interval the limits follow (5 min with sugarmate, about 60 without); absent = 5
  uploadRhythmLearning?: boolean; // no upload gap seen yet: uploadIntervalMinutes is a lenient placeholder
  userMode?: 'standard' | 'sleep' | 'exercise';  // absent = unknown
  controlIq?: 'on' | 'off' | 'suspended';        // absent = unknown
  cgmSessionStart?: Date;     // newest cgm session start; absent = unknown/stopped
  chartEvents?: ChartEventMarker[];  // last-24h bolus/suspend/site markers
  basalSeries?: BasalPoint[];        // last-24h commanded basal rate points
}
