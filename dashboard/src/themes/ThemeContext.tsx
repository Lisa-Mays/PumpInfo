import { createContext, useContext, useState, useEffect, useCallback, type ReactNode } from 'react';
import { THEMES, DEFAULT_THEME, LEGACY_THEME_MAP, type ThemeId, type ThemeDefinition } from './definitions';

interface ThemeContextValue {
  themeId: ThemeId;
  theme: ThemeDefinition;
  setTheme: (id: ThemeId) => void;
}

const ThemeContext = createContext<ThemeContextValue>({
  themeId: DEFAULT_THEME,
  theme: THEMES[DEFAULT_THEME],
  setTheme: () => {},
});

// v2: the 2.x theme lineup. v1 ids (including old "glass") migrate once via LEGACY_THEME_MAP.
const STORAGE_KEY = 'pumpdash_theme_v2';
const LEGACY_STORAGE_KEY = 'pumpdash_theme';

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [themeId, setThemeId] = useState<ThemeId>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved && saved in THEMES) return saved as ThemeId;
      const legacy = localStorage.getItem(LEGACY_STORAGE_KEY);
      if (legacy) {
        // legacy map wins: v1 "glass" was the navy default, whose successor is midnight
        const mapped = (LEGACY_THEME_MAP[legacy] ?? (legacy in THEMES ? legacy : undefined)) as ThemeId | undefined;
        if (mapped && mapped in THEMES) {
          localStorage.setItem(STORAGE_KEY, mapped);
          return mapped;
        }
      }
    } catch {}
    return DEFAULT_THEME;
  });

  const theme = THEMES[themeId];

  // Apply CSS variables to :root whenever theme changes
  useEffect(() => {
    const root = document.documentElement;
    for (const [key, value] of Object.entries(theme.vars)) {
      root.style.setProperty(key, value);
    }

    document.body.style.fontFamily = theme.vars['--font-body'] || "'Inter', sans-serif";

    // data attributes drive the scanline/CRT/glass treatments in index.css
    document.body.dataset.scanlines = theme.scanlines ? '1' : '0';
    document.body.dataset.crt = theme.crtVignette ? '1' : '0';
    document.body.dataset.glass = theme.glassSurfaces ? '1' : '0';
    document.body.dataset.theme = themeId;
  }, [theme, themeId]);

  const setTheme = useCallback((id: ThemeId) => {
    setThemeId(id);
    try { localStorage.setItem(STORAGE_KEY, id); } catch {}
  }, []);

  return (
    <ThemeContext.Provider value={{ themeId, theme, setTheme }}>
      {children}
    </ThemeContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components -- hook co-located with its provider
export function useTheme() {
  return useContext(ThemeContext);
}
