import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  optimizeDeps: { include: ['three'] },
  build: { chunkSizeWarningLimit: 1000 },
  server: { host: '0.0.0.0', proxy: { '/api': 'http://127.0.0.1:8000', '/data': 'http://127.0.0.1:8000' } },
});
