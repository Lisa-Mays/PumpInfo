import { invoke, isTauri } from '@tauri-apps/api/core';

/** minimize to tray is offered on windows, where the tray sits by the clock */
export const traySupported = isTauri() && navigator.userAgent.includes('Windows');

/** tells the shell whether minimizing should hide the window to the tray */
export function setMinimizeToTray(enabled: boolean): void {
  if (!traySupported) return;
  invoke('set_minimize_to_tray', { enabled }).catch(err => console.error('[Tray] Setting not applied:', err));
}
