import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
// bundled, not fetched from google fonts: works offline and keeps the csp local
import '@fontsource/inter/latin-400.css';
import '@fontsource/inter/latin-500.css';
import '@fontsource/inter/latin-600.css';
import '@fontsource/inter/latin-700.css';
import '@fontsource/ibm-plex-mono/latin-400.css';
import '@fontsource/ibm-plex-mono/latin-500.css';
import '@fontsource/ibm-plex-mono/latin-600.css';
import '@fontsource/ibm-plex-mono/latin-700.css';
import '@fontsource/fira-code/latin-600.css';
import '@fontsource/fira-code/latin-700.css';
import './index.css';
import App from './App';
import { WindowBar } from './components/WindowBar';
import { ThemeProvider } from './themes/ThemeContext';
import { SettingsProvider } from './hooks/useSettings';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ThemeProvider>
      <SettingsProvider>
        <WindowBar />
        <App />
      </SettingsProvider>
    </ThemeProvider>
  </StrictMode>,
);
