import { defineConfig } from 'vite';

export default defineConfig({
  build: { outDir: '../src/raglab/static', emptyOutDir: true },
  server: { proxy: { '/api': 'http://127.0.0.1:8000', '/reports': 'http://127.0.0.1:8000' } },
});
