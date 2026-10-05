import { createContext, useContext, useState, useEffect, useCallback, type ReactNode } from 'react';
import { THEMES, DEFAULT_THEME, type ThemeId, type ThemeDefinition } from './definitions';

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

// v2: the 2.x theme ids. a 1.x choice under the old key is not carried over
const STORAGE_KEY = 'pumpdash_theme_v2';

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [themeId, setThemeId] = useState<ThemeId>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved && saved in THEMES) return saved as ThemeId;
    } catch { /* storage unavailable: default theme */ }
    return DEFAULT_THEME;
  });

  const theme = THEMES[themeId];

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
    try { localStorage.setItem(STORAGE_KEY, id); } catch { /* not remembered */ }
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
