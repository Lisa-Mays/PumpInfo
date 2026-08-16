export type ThemeId = 'midnight' | 'oled' | 'light' | 'slate' | 'glass' | 'retro';

export interface ThemeDefinition {
  id: ThemeId;
  name: string;
  /** true when the theme reads as dark (drives chart cursor/active-dot contrast) */
  dark: boolean;
  vars: Record<string, string>;
  chartGlow: boolean;
  dotStyle: 'circle' | 'diamond';
  scanlines: boolean;
  crtVignette: boolean;
  /** gradient page background + backdrop-blur on cards */
  glassSurfaces: boolean;
}

/**
 * Semantic color contract — identical MEANING in every theme:
 *   --glucose-in-range   green family
 *   --glucose-high       amber/yellow family   (above range)
 *   --glucose-urgent-high  deep orange         (well above range)
 *   --glucose-low        red family            (below range)
 *   --glucose-urgent-low deep red              (well below range)
 *   --status-ok / --status-warn / --status-danger  connection & device states
 * Values may be tuned per theme for contrast, never repurposed.
 */

// shared dark-background semantic palette
const DARK_SEMANTIC = {
  '--glucose-in-range': '#22c55e',
  '--glucose-high': '#f59e0b',
  '--glucose-urgent-high': '#f97316',
  '--glucose-low': '#ef4444',
  '--glucose-urgent-low': '#dc2626',
  // legacy alias still referenced as a generic "danger" red in a few places
  '--glucose-urgent': '#ef4444',
  '--status-ok': '#22c55e',
  '--status-warn': '#f59e0b',
  '--status-danger': '#ef4444',
  '--trend-rising': '#f59e0b',
  '--trend-falling': '#3b82f6',
  '--trend-steady': '#22c55e',
};

const BASE_FONTS = {
  '--font-body': "'Inter', sans-serif",
  '--font-display': "'Inter', sans-serif",
};

export const THEMES: Record<ThemeId, ThemeDefinition> = {
  midnight: {
    id: 'midnight', name: 'Midnight', dark: true,
    vars: { ...DARK_SEMANTIC, ...BASE_FONTS,
      '--bg-primary': '#0f172a',
      '--bg-secondary': 'rgba(255,255,255,0.04)',
      '--bg-card': 'rgba(255,255,255,0.05)',
      '--bg-sidebar': '#0d1425',
      '--bg-elevated': '#16203a',
      '--border': 'rgba(255,255,255,0.09)',
      '--border-strong': 'rgba(255,255,255,0.16)',
      '--text-primary': '#f1f5f9', '--text-secondary': '#94a3b8', '--text-muted': '#64748b',
      '--accent': '#6366f1', '--accent-hover': '#818cf8', '--accent-contrast': '#ffffff',
      '--pill-bg': 'rgba(255,255,255,0.04)', '--pill-border': 'rgba(255,255,255,0.09)',
      '--pill-accent-bg': 'rgba(99,102,241,0.14)', '--pill-accent-border': 'rgba(99,102,241,0.32)',
      '--pill-accent-text': '#a5b4fc',
      '--chart-line': '#6366f1',
      '--chart-basal': '#6366f1',
      '--chart-band': 'rgba(34,197,94,0.055)',
      '--chart-grid': 'rgba(255,255,255,0.05)',
      '--shadow-pop': '0 10px 30px rgba(0,0,0,0.45)',
    },
    chartGlow: false, dotStyle: 'circle', scanlines: false, crtVignette: false, glassSurfaces: false,
  },

  oled: {
    id: 'oled', name: 'OLED', dark: true,
    vars: { ...DARK_SEMANTIC, ...BASE_FONTS,
      '--bg-primary': '#000000',
      '--bg-secondary': '#050505',
      '--bg-card': '#070707',
      '--bg-sidebar': '#000000',
      '--bg-elevated': '#101012',
      '--border': '#1c1c1f',
      '--border-strong': '#2c2c30',
      '--text-primary': '#e7e9ee', '--text-secondary': '#8b919e', '--text-muted': '#565b66',
      '--accent': '#38bdf8', '--accent-hover': '#7dd3fc', '--accent-contrast': '#062033',
      '--pill-bg': '#0a0a0c', '--pill-border': '#1c1c1f',
      '--pill-accent-bg': 'rgba(56,189,248,0.10)', '--pill-accent-border': 'rgba(56,189,248,0.28)',
      '--pill-accent-text': '#7dd3fc',
      '--chart-line': '#38bdf8',
      '--chart-basal': '#38bdf8',
      '--chart-band': 'rgba(34,197,94,0.05)',
      '--chart-grid': 'rgba(255,255,255,0.04)',
      '--shadow-pop': '0 10px 30px rgba(0,0,0,0.8)',
    },
    chartGlow: false, dotStyle: 'circle', scanlines: false, crtVignette: false, glassSurfaces: false,
  },

  light: {
    id: 'light', name: 'Light', dark: false,
    vars: { ...BASE_FONTS,
      // darker semantic values for contrast on white (AA at these sizes)
      '--glucose-in-range': '#16a34a',
      '--glucose-high': '#d97706',
      '--glucose-urgent-high': '#ea580c',
      '--glucose-low': '#dc2626',
      '--glucose-urgent-low': '#b91c1c',
      '--glucose-urgent': '#dc2626',
      '--status-ok': '#16a34a',
      '--status-warn': '#d97706',
      '--status-danger': '#dc2626',
      '--trend-rising': '#d97706',
      '--trend-falling': '#2563eb',
      '--trend-steady': '#16a34a',
      '--bg-primary': '#f4f6fa',
      '--bg-secondary': '#ffffff',
      '--bg-card': '#ffffff',
      '--bg-sidebar': '#eef1f7',
      '--bg-elevated': '#ffffff',
      '--border': '#e2e7f0',
      '--border-strong': '#c9d2e0',
      '--text-primary': '#0f172a', '--text-secondary': '#475569', '--text-muted': '#8494ab',
      '--accent': '#4f46e5', '--accent-hover': '#6366f1', '--accent-contrast': '#ffffff',
      '--pill-bg': '#f8fafc', '--pill-border': '#e2e7f0',
      '--pill-accent-bg': 'rgba(79,70,229,0.07)', '--pill-accent-border': 'rgba(79,70,229,0.25)',
      '--pill-accent-text': '#4f46e5',
      '--chart-line': '#4f46e5',
      '--chart-basal': '#4f46e5',
      '--chart-band': 'rgba(22,163,74,0.06)',
      '--chart-grid': 'rgba(15,23,42,0.05)',
      '--shadow-pop': '0 10px 30px rgba(15,23,42,0.14)',
    },
    chartGlow: false, dotStyle: 'circle', scanlines: false, crtVignette: false, glassSurfaces: false,
  },

  slate: {
    id: 'slate', name: 'Slate', dark: true,
    vars: { ...DARK_SEMANTIC, ...BASE_FONTS,
      '--bg-primary': '#1b1e24',
      '--bg-secondary': 'rgba(255,255,255,0.035)',
      '--bg-card': 'rgba(255,255,255,0.045)',
      '--bg-sidebar': '#171a1f',
      '--bg-elevated': '#242830',
      '--border': 'rgba(255,255,255,0.08)',
      '--border-strong': 'rgba(255,255,255,0.15)',
      '--text-primary': '#e8eaed', '--text-secondary': '#9aa3af', '--text-muted': '#666e79',
      '--accent': '#8fa8c7', '--accent-hover': '#aec2da', '--accent-contrast': '#151a22',
      '--pill-bg': 'rgba(255,255,255,0.035)', '--pill-border': 'rgba(255,255,255,0.08)',
      '--pill-accent-bg': 'rgba(143,168,199,0.12)', '--pill-accent-border': 'rgba(143,168,199,0.3)',
      '--pill-accent-text': '#aec2da',
      '--chart-line': '#8fa8c7',
      '--chart-basal': '#8fa8c7',
      '--chart-band': 'rgba(34,197,94,0.05)',
      '--chart-grid': 'rgba(255,255,255,0.045)',
      '--shadow-pop': '0 10px 30px rgba(0,0,0,0.5)',
    },
    chartGlow: false, dotStyle: 'circle', scanlines: false, crtVignette: false, glassSurfaces: false,
  },

  glass: {
    id: 'glass', name: 'Glass', dark: true,
    vars: { ...DARK_SEMANTIC, ...BASE_FONTS,
      '--bg-primary': '#0b1120',
      '--bg-secondary': 'rgba(255,255,255,0.055)',
      '--bg-card': 'rgba(255,255,255,0.07)',
      '--bg-sidebar': 'rgba(255,255,255,0.03)',
      '--bg-elevated': 'rgba(30,41,66,0.92)',
      '--border': 'rgba(255,255,255,0.12)',
      '--border-strong': 'rgba(255,255,255,0.22)',
      '--text-primary': '#f1f5f9', '--text-secondary': '#9fb0c8', '--text-muted': '#6b7a93',
      '--accent': '#818cf8', '--accent-hover': '#a5b4fc', '--accent-contrast': '#10142e',
      '--pill-bg': 'rgba(255,255,255,0.06)', '--pill-border': 'rgba(255,255,255,0.12)',
      '--pill-accent-bg': 'rgba(129,140,248,0.16)', '--pill-accent-border': 'rgba(129,140,248,0.38)',
      '--pill-accent-text': '#c7d2fe',
      '--chart-line': '#818cf8',
      '--chart-basal': '#818cf8',
      '--chart-band': 'rgba(34,197,94,0.06)',
      '--chart-grid': 'rgba(255,255,255,0.06)',
      '--shadow-pop': '0 10px 30px rgba(0,0,0,0.5)',
    },
    chartGlow: false, dotStyle: 'circle', scanlines: false, crtVignette: false, glassSurfaces: true,
  },

  retro: {
    id: 'retro', name: 'Retro Terminal', dark: true,
    vars: {
      '--glucose-in-range': '#33ff33',
      '--glucose-high': '#ffb300',
      '--glucose-urgent-high': '#ff8800',
      '--glucose-low': '#ff4444',
      '--glucose-urgent-low': '#ff2222',
      '--glucose-urgent': '#ff4444',
      '--status-ok': '#33ff33',
      '--status-warn': '#ffb300',
      '--status-danger': '#ff4444',
      '--trend-rising': '#ffb300',
      '--trend-falling': '#33aaff',
      '--trend-steady': '#33ff33',
      '--bg-primary': '#080808',
      '--bg-secondary': 'rgba(51,255,51,0.02)',
      '--bg-card': 'transparent',
      '--bg-sidebar': '#080808',
      '--bg-elevated': '#0d140d',
      '--border': '#1a3a1a',
      '--border-strong': '#2a5a2a',
      '--text-primary': '#33ff33', '--text-secondary': '#1a8b1a', '--text-muted': '#146214',
      '--accent': '#33ff33', '--accent-hover': '#66ff66', '--accent-contrast': '#04140a',
      '--pill-bg': 'transparent', '--pill-border': '#1a3a1a',
      '--pill-accent-bg': 'rgba(51,255,51,0.06)', '--pill-accent-border': '#2a5a2a',
      '--pill-accent-text': '#33ff33',
      '--chart-line': '#33ff33',
      '--chart-basal': '#33ff33',
      '--chart-band': 'rgba(51,255,51,0.04)',
      '--chart-grid': 'rgba(51,255,51,0.05)',
      '--shadow-pop': '0 10px 30px rgba(0,0,0,0.7)',
      '--font-body': "'IBM Plex Mono', monospace",
      '--font-display': "'Fira Code', monospace",
    },
    chartGlow: true, dotStyle: 'diamond', scanlines: true, crtVignette: true, glassSurfaces: false,
  },
};

export const THEME_ORDER: ThemeId[] = ['midnight', 'oled', 'light', 'slate', 'glass', 'retro'];
export const DEFAULT_THEME: ThemeId = 'midnight';

/** saved ids from the 1.x theme lineup map to their closest successor */
export const LEGACY_THEME_MAP: Record<string, ThemeId> = {
  neon: 'oled',
  cyberpunk: 'slate',
  // old "glass" was the navy default; its successor is midnight
  glass: 'midnight',
};
