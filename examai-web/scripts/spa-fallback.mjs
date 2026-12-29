#!/usr/bin/env node
// Safety net for static hosts without a "/* -> /index.html" rewrite (e.g. a Render Static Site created by hand).
// Render serves dist/404.html for any address that is not a real file, so a copy of index.html lets the React app
// open /login, /admin/login, /status ... directly and after a refresh. The proper fix is still the Render rewrite rule.
import fs from 'node:fs'
const src = 'dist/index.html', dst = 'dist/404.html'
if (!fs.existsSync(src)) { console.error('spa-fallback: dist/index.html not found - run vite build first'); process.exit(1) }
fs.copyFileSync(src, dst); console.log('✔ dist/404.html written (SPA fallback)')
