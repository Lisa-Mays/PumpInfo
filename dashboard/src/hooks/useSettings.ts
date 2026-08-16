import { useState, useCallback } from 'react';

export interface Settings {
  siteDisplay: 'last' | 'countdown';
  siteIntervalDays: number;  // 1-10
  showLiveIndicator: boolean;
}

// only user-chosen values are persisted; absent keys fall back to defaults
// (pump-reported siteChangeDays when available, otherwise the constants)
type StoredSettings = Partial<Settings>;

const STORAGE_KEY = 'pumpdash_settings';

function clampDays(n: number): number {
  return Math.min(10, Math.max(1, Math.round(n)));
}

export function useSettings(pumpIntervalDays?: number) {
  const [stored, setStored] = useState<StoredSettings>(() => {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') return parsed as StoredSettings;
      }
    } catch {}
    return {};
  });

  const update = useCallback((patch: Partial<Settings>) => {
    setStored(prev => {
      const next = { ...prev, ...patch };
      try { localStorage.setItem(STORAGE_KEY, JSON.stringify(next)); } catch {}
      return next;
    });
  }, []);

  const storedDays = typeof stored.siteIntervalDays === 'number' && Number.isFinite(stored.siteIntervalDays)
    ? clampDays(stored.siteIntervalDays)
    : undefined;

  const settings: Settings = {
    siteDisplay: stored.siteDisplay === 'countdown' ? 'countdown' : 'last',
    siteIntervalDays: storedDays ?? (pumpIntervalDays != null ? clampDays(pumpIntervalDays) : 3),
    showLiveIndicator: stored.showLiveIndicator === true,
  };

  return { settings, update };
}
