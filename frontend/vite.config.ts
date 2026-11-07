import { fileURLToPath, URL } from 'node:url';
import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';

// The backend runs on 127.0.0.1:8787. In dev, Vite proxies /api and /files to
// it so the Vue app can call same-origin endpoints (no CORS in the browser).
//
// The app follows Feature-Sliced Design. `@` resolves to the FSD layers root
// (frontend/src/), so imports read `@/pages/transcribe`, `@/shared/api`, etc.
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8787', changeOrigin: true },
      '/files': { target: 'http://127.0.0.1:8787', changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: false,
  },
});
