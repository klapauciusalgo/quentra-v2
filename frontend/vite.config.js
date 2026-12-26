import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  // Same browser support as before Vite 7 raised its default.
  build: { target: ['es2020', 'edge88', 'firefox78', 'chrome87', 'safari14'] },
  server: {
    port: 5173,
    host: 'localhost',
    proxy: {
      '/api': {
        // Keep the browser's Host header: the backend compares it with Origin.
        target: 'http://127.0.0.1:8080',
      },
      '/ws': {
        target: 'ws://127.0.0.1:8080',
        ws: true,
      }
    }
  }
});
