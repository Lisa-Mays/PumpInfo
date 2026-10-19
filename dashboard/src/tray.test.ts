import { afterEach, describe, expect, it, vi } from 'vitest';

const { invoke } = vi.hoisted(() => ({ invoke: vi.fn(async () => undefined) }));
vi.mock('@tauri-apps/api/core', () => ({ isTauri: () => true, invoke }));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
  invoke.mockClear();
});

describe('minimize to tray', () => {
  it('passes the setting to the shell on windows', async () => {
    vi.stubGlobal('navigator', { userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)' });
    const { traySupported, setMinimizeToTray } = await import('./tray');
    expect(traySupported).toBe(true);
    setMinimizeToTray(true);
    setMinimizeToTray(false);
    expect(invoke.mock.calls).toEqual([
      ['set_minimize_to_tray', { enabled: true }],
      ['set_minimize_to_tray', { enabled: false }],
    ]);
  });

  it('is not offered on macos', async () => {
    vi.stubGlobal('navigator', { userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)' });
    const { traySupported, setMinimizeToTray } = await import('./tray');
    expect(traySupported).toBe(false);
    setMinimizeToTray(true);
    expect(invoke).not.toHaveBeenCalled();
  });
});
