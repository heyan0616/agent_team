import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The FastAPI backend runs at 127.0.0.1:8000 in development. Everything under
// /api (REST and the Run WebSocket) is proxied there, so the SPA only ever
// talks to same-origin URLs and the WebSocket URL can be derived from
// window.location.
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: false,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        ws: true,
      },
      '/health': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  preview: {
    host: '127.0.0.1',
    port: 4173,
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    chunkSizeWarningLimit: 900,
  },
});
