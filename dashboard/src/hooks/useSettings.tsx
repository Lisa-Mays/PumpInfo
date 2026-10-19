import { createContext, useContext, useState, useCallback, type ReactNode } from 'react';
import type { GlucoseUnits } from '../units';
import { SENSOR_DAY_CHOICES, type SensorDays } from '../config';

export interface OverlaySettings {
  basal: boolean;
  boluses: boolean;
  corrections: boolean;  // manual and auto corrections
  siteChanges: boolean;
  suspends: boolean;
}

export type TandemRegion = 'US' | 'EU';

export interface Settings {
  siteDisplay: 'last' | 'countdown';
  siteIntervalDays: number;  // 1-10
  sensorDays: SensorDays;
  units: GlucoseUnits;
  showLiveIndicator: boolean;
  glanceMode: boolean;       // huge across-the-room layout
  minimizeToTray: boolean;   // windows: minimizing hides the taskbar button, the tray icon restores
  overlays: OverlaySettings;
  /** the data centre the next tandem sign-in goes to */
  tandemRegion: TandemRegion;
  /** the not-for-medical-use notice version agreed to (0 = never) and when */
  noticeAgreedVersion: number;
  noticeAgreedAt: string | null;
  /** the optional dexcom step after the first tandem sign-in was answered */
  dexcomStepDone: boolean;
}

// only user-chosen values are persisted; absent keys fall back to defaults
// (pump-reported siteChangeDays when available, otherwise the constants)
type StoredSettings = Partial<Omit<Settings, 'overlays'>> & { overlays?: Partial<OverlaySettings> };

const STORAGE_KEY = 'pumpdash_settings';
/** every key the app keeps in this browser profile starts with this; delete all data removes them */
const STORAGE_PREFIX = 'pumpdash_';

function clampDays(n: number): number {
  return Math.min(10, Math.max(1, Math.round(n)));
}

function readStored(): StoredSettings {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object') return parsed as StoredSettings;
    }
  } catch { /* unreadable or corrupt: defaults */ }
  return {};
}

function resolve(stored: StoredSettings, pumpIntervalDays?: number): Settings {
  const storedDays = typeof stored.siteIntervalDays === 'number' && Number.isFinite(stored.siteIntervalDays)
    ? clampDays(stored.siteIntervalDays)
    : undefined;
  return {
    siteDisplay: stored.siteDisplay === 'countdown' ? 'countdown' : 'last',
    siteIntervalDays: storedDays ?? (pumpIntervalDays != null ? clampDays(pumpIntervalDays) : 3),
    sensorDays: (SENSOR_DAY_CHOICES as readonly number[]).includes(stored.sensorDays as number) ? stored.sensorDays as SensorDays : 10,
    units: stored.units === 'mmol' ? 'mmol' : 'mgdl',
    showLiveIndicator: stored.showLiveIndicator === true,
    glanceMode: stored.glanceMode === true,
    minimizeToTray: stored.minimizeToTray === true,
    // all overlays default on; only an explicit false hides one
    overlays: {
      basal: stored.overlays?.basal !== false,
      boluses: stored.overlays?.boluses !== false,
      corrections: stored.overlays?.corrections !== false,
      siteChanges: stored.overlays?.siteChanges !== false,
      suspends: stored.overlays?.suspends !== false,
    },
    tandemRegion: stored.tandemRegion === 'EU' ? 'EU' : 'US',
    noticeAgreedVersion: typeof stored.noticeAgreedVersion === 'number' ? stored.noticeAgreedVersion : 0,
    noticeAgreedAt: typeof stored.noticeAgreedAt === 'string' ? stored.noticeAgreedAt : null,
    dexcomStepDone: stored.dexcomStepDone === true,
  };
}

interface SettingsContextValue {
  stored: StoredSettings;
  update: (patch: Partial<Settings>) => void;
  /** delete all data: every key this app keeps, settings and theme included */
  resetAll: () => void;
}

const SettingsContext = createContext<SettingsContextValue>({
  stored: {},
  update: () => {},
  resetAll: () => {},
});

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [stored, setStored] = useState<StoredSettings>(readStored);

  const update = useCallback((patch: Partial<Settings>) => {
    setStored(prev => {
      const next = { ...prev, ...patch };
      try { localStorage.setItem(STORAGE_KEY, JSON.stringify(next)); } catch { /* not remembered */ }
      return next;
    });
  }, []);

  const resetAll = useCallback(() => {
    try {
      const keys: string[] = [];
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (k?.startsWith(STORAGE_PREFIX)) keys.push(k);
      }
      keys.forEach(k => localStorage.removeItem(k));
    } catch { /* storage unavailable: nothing kept to remove */ }
    setStored({});
  }, []);

  return (
    <SettingsContext.Provider value={{ stored, update, resetAll }}>
      {children}
    </SettingsContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components -- hook co-located with its provider
export function useSettings(pumpIntervalDays?: number) {
  const { stored, update, resetAll } = useContext(SettingsContext);
  return { settings: resolve(stored, pumpIntervalDays), update, resetAll };
}
