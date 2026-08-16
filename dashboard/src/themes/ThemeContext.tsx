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

const STORAGE_KEY = 'pumpdash_theme';

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [themeId, setThemeId] = useState<ThemeId>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved && saved in THEMES) return saved as ThemeId;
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

    // Set body font
    document.body.style.fontFamily = theme.vars['--font-body'] || "'Inter', sans-serif";

    // Toggle CRT effects via data attributes
    document.body.dataset.scanlines = theme.scanlines ? '1' : '0';
    document.body.dataset.crt = theme.crtVignette ? '1' : '0';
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

// eslint-disable-next-line react-refresh/only-export-components -- conventional context hook co-located with its provider
export function useTheme() {
  return useContext(ThemeContext);
}