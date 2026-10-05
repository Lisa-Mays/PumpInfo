import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react-swc'
import tailwindcss from '@tailwindcss/vite'
import pkg from './package.json' with { type: 'json' }

export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version),
  },
  clearScreen: false,
  server: {
    port: 5173,
    strictPort: true,
  },
  // only TAURI_ENV_* (platform, debug flags); never TAURI_SIGNING_PRIVATE_KEY and friends
  envPrefix: ['VITE_', 'TAURI_ENV_'],
  build: {
    // tailwind 4's css needs chrome 111 / safari 16.4 (macOS 13.3, the bundle's minimum)
    target: ['es2022', 'chrome111', 'safari16.4'],
    minify: !process.env.TAURI_ENV_DEBUG,
    sourcemap: !!process.env.TAURI_ENV_DEBUG,
    // loaded from local disk by the desktop shell, so one large chunk costs nothing
    chunkSizeWarningLimit: 1000,
  },
})
