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
}

export interface GlucoseRange {
  urgentLow: number;   // default 55
  low: number;         // default 70
  high: number;        // default 180
  urgentHigh: number;  // default 250
}

export type GlucoseZone = 'urgentHigh' | 'high' | 'inRange' | 'low' | 'urgentLow';

export interface DexcomCredentials {
  username: string;
  password: string;
  region: 'us' | 'ous' | 'jp';
}

export interface DexcomSession {
  sessionId: string;
  accountId: string;
  createdAt: number;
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

export interface PumpStatus {
  batteryPercent: number | null;
  insulinRemaining: number | null;
  lastChargeTime: Date | null;
  lastSiteChange: Date | null;
  lastUploadTime: Date | null;
  activeExtendedBolus: ActiveExtendedBolus | null;
}

export interface DashboardData {
  currentGlucose: GlucoseReading | null;
  glucoseHistory: GlucoseReading[];
  lastBolus: BolusEvent | null;
  pumpStatus: PumpStatus;
  iob: number | null;         // insulin on board
  dailyCarbs: number | null;
  averageBG: number | null;
  connectionStatus: 'connected' | 'connecting' | 'error' | 'stale';
  lastError: string | null;
}