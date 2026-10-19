import { invoke, isTauri } from '@tauri-apps/api/core';

/** opens one of the app's web pages (config LINKS) in the browser. the shell
 *  refuses any page not on its own list */
export function openLink(url: string): void {
  if (isTauri()) {
    invoke('open_link', { url }).catch(err => console.error('[Links] Not opened:', err));
  } else {
    window.open(url, '_blank', 'noopener');
  }
}
