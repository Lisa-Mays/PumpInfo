import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@tauri-apps/api/core', () => ({
  isTauri: () => true,
  invoke: vi.fn(async (cmd: string) => (cmd === 'api_token' ? 'tok' : undefined)),
}));

afterEach(() => vi.unstubAllGlobals());

describe('api inside the desktop shell', () => {
  it('sends the token on requests and offers it to the websocket', async () => {
    const fetchMock = vi.fn(async () => new Response('{}'));
    vi.stubGlobal('fetch', fetchMock);
    const sockets: unknown[][] = [];
    vi.stubGlobal('WebSocket', class { constructor(...args: unknown[]) { sockets.push(args); } });

    const { apiFetch, openSocket, tokenReady } = await import('./api');
    await apiFetch('/health', { headers: { 'Content-Type': 'application/json' } });
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    const headers = new Headers(init.headers);
    expect(url).toBe('http://127.0.0.1:8765/health');
    expect(headers.get('Authorization')).toBe('Bearer tok');
    expect(headers.get('Content-Type')).toBe('application/json');

    await tokenReady;
    openSocket();
    expect(sockets[0]).toEqual(['ws://127.0.0.1:8765/ws', ['pumpdash', 'token.tok']]);
  });
});
