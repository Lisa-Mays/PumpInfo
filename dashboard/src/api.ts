import { invoke, isTauri } from '@tauri-apps/api/core';
import { API_URL, WS_URL } from './config';

// the desktop shell starts the backend with a per-launch token that every
// request must carry, so other users of this pc, and programs that can only
// send it requests, can't read the data or drive the accounts. run from
// source in a browser there is no shell and the backend asks for no token.
let token: string | null = null;

export const tokenReady: Promise<void> = isTauri()
  ? invoke<string>('api_token').then(t => { token = t; }, err => { console.error('[API] No token from the shell:', err); })
  : Promise.resolve();

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  await tokenReady;
  const headers = new Headers(init.headers);
  if (token) headers.set('Authorization', `Bearer ${token}`);
  return fetch(`${API_URL}${path}`, { ...init, headers });
}

/** call after tokenReady. browsers can't set websocket headers, so the token rides as a subprotocol */
export function openSocket(): WebSocket {
  return token ? new WebSocket(WS_URL, ['pumpdash', `token.${token}`]) : new WebSocket(WS_URL);
}
