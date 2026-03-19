import { useTheme } from '../themes/ThemeContext';
import { THEMES, THEME_ORDER } from '../themes/definitions';

export function ThemeSwitcher() {
  const { themeId, setTheme } = useTheme();

  return (
    <div className="flex items-center gap-0.5">
      {THEME_ORDER.map(id => {
        const t = THEMES[id];
        const isActive = id === themeId;
        return (
          <button
            key={id}
            onClick={() => setTheme(id)}
            title={t.name}
            className="transition-all duration-200"
            style={{
              padding: '2px 8px',
              borderRadius: '6px',
              fontSize: '10px',
              fontWeight: isActive ? 600 : 400,
              border: `1px solid ${isActive ? 'var(--accent)' : 'transparent'}`,
              background: isActive ? 'var(--pill-accent-bg)' : 'transparent',
              color: isActive ? 'var(--accent)' : 'var(--text-muted)',
              cursor: 'pointer',
              fontFamily: 'var(--font-body)',
              letterSpacing: '0.5px',
            }}
          >
            <span style={{ marginRight: '3px' }}>{t.icon}</span>
            {t.name}
          </button>
        );
      })}
    </div>
  );
}