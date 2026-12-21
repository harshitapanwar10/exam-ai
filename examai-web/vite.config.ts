import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev: /api is proxied to the Django server, so no CORS is needed. Production/APK builds set VITE_API_URL.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { '/api': { target: process.env.API_PROXY || 'http://127.0.0.1:8000', changeOrigin: true } } },
  preview: { proxy: { '/api': { target: process.env.API_PROXY || 'http://127.0.0.1:8000', changeOrigin: true } } },
  build: { chunkSizeWarningLimit: 900 },
})
