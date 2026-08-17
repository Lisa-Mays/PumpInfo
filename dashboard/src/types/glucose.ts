export type TrendDirection =
  | 'DoubleUp'
  | 'SingleUp'
  | 'FortyFiveUp'
  | 'Flat'
  | 'FortyFiveDown'
  | 'SingleDown'
  | 'DoubleDown'
  | 'NotComputable'
  | 'RateOutOfRange'
  | 'None';

export interface GlucoseReading {
  value: number;           // mg/dL
  mmolL: number;           // mmol/L
  trend: TrendDirection;
  trendArrow: string;      // Unicode arrow
  trendDescription: string;
  timestamp: Date;
  isStale: boolean;        // >10 min old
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
  type: 'standard' | 'automatic' | 'override';
  units: number;
  carbs: number | null;
  timestamp: Date;
}

export interface ActiveExtendedBolus {
  bolusid: number;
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
  highThreshold?: number;  // pump-profile high glucose threshold (mg/dL)
  lowThreshold?: number;   // pump-profile low glucose threshold (mg/dL)
  siteChangeDays?: number; // pump-profile site-change reminder interval (days)
  userMode?: 'standard' | 'sleep' | 'exercise';  // absent = unknown
  controlIq?: 'on' | 'off' | 'suspended';        // absent = unknown
  currentBasalRate?: number;  // commanded basal rate (u/h), 0 while suspended
  cgmSessionStart?: Date;     // newest cgm session start; absent = unknown/stopped
  chartEvents?: ChartEventMarker[];  // last-24h bolus/suspend/site markers
  basalSeries?: BasalPoint[];        // last-24h commanded basal rate points
}