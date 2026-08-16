import { useTheme } from '../themes/ThemeContext';
import { THEMES, THEME_ORDER } from '../themes/definitions';

export function ThemeSwitcher() {
  const { themeId, setTheme } = useTheme();

  return (
    <select
      value={themeId}
      onChange={e => setTheme(e.target.value as typeof themeId)}
      aria-label="Theme"
      className="text-[11px] font-medium rounded-md transition-colors cursor-pointer"
      style={{
        padding: '3px 7px',
        background: 'var(--pill-accent-bg)',
        border: '1px solid var(--pill-accent-border)',
        color: 'var(--pill-accent-text)',
        fontFamily: 'var(--font-body)',
      }}
    >
      {THEME_ORDER.map(id => {
        const t = THEMES[id];
        return (
          <option key={id} value={id}>
            {t.name}
          </option>
        );
      })}
    </select>
  );
}