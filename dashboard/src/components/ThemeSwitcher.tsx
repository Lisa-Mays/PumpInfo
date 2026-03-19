import { useTheme } from '../themes/ThemeContext';
import { THEMES, THEME_ORDER } from '../themes/definitions';

export function ThemeSwitcher() {
  const { themeId, setTheme } = useTheme();
  const current = THEMES[themeId];

  return (
    <select
      value={themeId}
      onChange={e => setTheme(e.target.value as typeof themeId)}
      className="text-[10px] font-medium rounded-md transition-colors cursor-pointer"
      style={{
        padding: '2px 6px',
        background: 'var(--pill-accent-bg)',
        border: '1px solid var(--pill-accent-border)',
        color: 'var(--accent)',
        fontFamily: 'var(--font-body)',
        outline: 'none',
      }}
    >
      {THEME_ORDER.map(id => {
        const t = THEMES[id];
        return (
          <option key={id} value={id}>
            {t.icon} {t.name}
          </option>
        );
      })}
    </select>
  );
}