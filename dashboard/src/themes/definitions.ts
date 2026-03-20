export type ThemeId = 'glass' | 'neon' | 'cyberpunk' | 'retro';

export interface ThemeDefinition {
  id: ThemeId;
  name: string;
  icon: string;
  vars: Record<string, string>;
  chartStroke: string;
  chartFill: string;
  chartGlow: boolean;
  dotStyle: 'circle' | 'diamond';
  scanlines: boolean;
  crtVignette: boolean;
}

const BASE_VARS = {
  '--glucose-in-range': '#22c55e',
  '--glucose-high': '#f97316',
  '--glucose-urgent': '#ef4444',
};

export const THEMES: Record<ThemeId, ThemeDefinition> = {
  glass: {
    id: 'glass', name: 'Glass', icon: '◆',
    vars: { ...BASE_VARS,
      '--bg-primary': '#0f172a', '--bg-secondary': 'rgba(255,255,255,0.05)',
      '--bg-card': 'rgba(255,255,255,0.08)', '--bg-sidebar': '#0d1425',
      '--border': 'rgba(255,255,255,0.08)',
      '--text-primary': '#f1f5f9', '--text-secondary': '#94a3b8', '--text-muted': '#64748b',
      '--accent': '#6366f1', '--accent-hover': '#818cf8',
      '--trend-rising': '#f97316', '--trend-falling': '#3b82f6', '--trend-steady': '#22c55e',
      '--pill-bg': 'rgba(255,255,255,0.05)', '--pill-border': 'rgba(255,255,255,0.08)',
      '--pill-accent-bg': 'rgba(99,102,241,0.15)', '--pill-accent-border': 'rgba(99,102,241,0.3)',
      '--pill-accent-text': '#a5b4fc',
      '--font-body': "'Inter', sans-serif", '--font-display': "'Inter', sans-serif",
    },
    chartStroke: '#6366f1', chartFill: '#6366f1', chartGlow: false, dotStyle: 'circle',
    scanlines: false, crtVignette: false,
  },
  neon: {
    id: 'neon', name: 'Neon', icon: '◇',
    vars: { ...BASE_VARS,
      '--bg-primary': '#050510', '--bg-secondary': 'rgba(0,255,200,0.02)',
      '--bg-card': 'rgba(0,255,200,0.01)', '--bg-sidebar': '#050510',
      '--border': 'rgba(0,255,200,0.1)',
      '--text-primary': '#c4d4e0', '--text-secondary': '#4a9a85', '--text-muted': '#2d5a4f',
      '--accent': '#00ffc8', '--accent-hover': '#33ffd6',
      '--glucose-in-range': '#00ffc8', '--glucose-high': '#ff6b2b', '--glucose-urgent': '#ff2d2d',
      '--trend-rising': '#ff6b2b', '--trend-falling': '#00a5ff', '--trend-steady': '#00ffc8',
      '--pill-bg': 'rgba(0,255,200,0.03)', '--pill-border': 'rgba(0,255,200,0.15)',
      '--pill-accent-bg': 'rgba(0,255,200,0.06)', '--pill-accent-border': 'rgba(0,255,200,0.25)',
      '--pill-accent-text': '#00ffc8',
      '--font-body': "'Orbitron', monospace", '--font-display': "'Orbitron', monospace",
    },
    chartStroke: '#00ffc8', chartFill: '#00ffc8', chartGlow: true, dotStyle: 'circle',
    scanlines: false, crtVignette: false,
  },
  cyberpunk: {
    id: 'cyberpunk', name: 'Cyber', icon: '▲',
    vars: { ...BASE_VARS,
      '--bg-primary': '#07060d', '--bg-secondary': 'rgba(255,45,120,0.03)',
      '--bg-card': 'rgba(0,229,255,0.01)', '--bg-sidebar': '#07060d',
      '--border': 'rgba(191,90,242,0.12)',
      '--text-primary': '#e0d4f5', '--text-secondary': '#8b6aad', '--text-muted': '#4a3560',
      '--accent': '#bf5af2', '--accent-hover': '#d17ff5',
      '--glucose-in-range': '#00e5ff', '--glucose-high': '#ff2d78', '--glucose-urgent': '#ff0040',
      '--trend-rising': '#ff2d78', '--trend-falling': '#00e5ff', '--trend-steady': '#bf5af2',
      '--pill-bg': 'rgba(255,45,120,0.03)', '--pill-border': 'rgba(255,45,120,0.15)',
      '--pill-accent-bg': 'rgba(191,90,242,0.08)', '--pill-accent-border': 'rgba(191,90,242,0.3)',
      '--pill-accent-text': '#bf5af2',
      '--font-body': "'Oxanium', sans-serif", '--font-display': "'Oxanium', sans-serif",
    },
    chartStroke: '#bf5af2', chartFill: '#bf5af2', chartGlow: true, dotStyle: 'circle',
    scanlines: false, crtVignette: false,
  },
  retro: {
    id: 'retro', name: 'Retro', icon: '█',
    vars: { ...BASE_VARS,
      '--bg-primary': '#080808', '--bg-secondary': 'rgba(51,255,51,0.02)',
      '--bg-card': 'transparent', '--bg-sidebar': '#080808',
      '--border': '#1a3a1a',
      '--text-primary': '#33ff33', '--text-secondary': '#1a6b1a', '--text-muted': '#145214',
      '--accent': '#33ff33', '--accent-hover': '#66ff66',
      '--glucose-in-range': '#33ff33', '--glucose-high': '#ffb300', '--glucose-urgent': '#ff4444',
      '--trend-rising': '#ffb300', '--trend-falling': '#33aaff', '--trend-steady': '#33ff33',
      '--pill-bg': 'transparent', '--pill-border': '#1a3a1a',
      '--pill-accent-bg': 'rgba(51,255,51,0.06)', '--pill-accent-border': '#2a5a2a',
      '--pill-accent-text': '#33ff33',
      '--font-body': "'IBM Plex Mono', monospace", '--font-display': "'Fira Code', monospace",
    },
    chartStroke: '#33ff33', chartFill: '#33ff33', chartGlow: true, dotStyle: 'diamond',
    scanlines: true, crtVignette: true,
  },
};

export const THEME_ORDER: ThemeId[] = ['glass', 'neon', 'cyberpunk', 'retro'];
export const DEFAULT_THEME: ThemeId = 'glass';