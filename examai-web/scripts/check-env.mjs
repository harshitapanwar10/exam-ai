#!/usr/bin/env node
// Usage:
//   node scripts/check-env.mjs native          -> validate VITE_API_URL before building the Android bundle
//   node scripts/check-env.mjs verify <dir>    -> scan a built bundle (dist/ or the Android assets) for placeholder URLs
import fs from 'node:fs'
import path from 'node:path'
import { apiUrlProblem } from './apiurl.mjs'

const [mode, dir] = process.argv.slice(2)
const die = m => { console.error('\n✖ ' + m + '\n'); process.exit(1) }

// Read .env.production / .env (same precedence Vite uses) when the variable is not already exported.
function fromEnvFiles() {
  for (const f of ['.env.production.local', '.env.production', '.env.local', '.env']) {
    if (!fs.existsSync(f)) continue
    const m = fs.readFileSync(f, 'utf8').match(/^\s*VITE_API_URL\s*=\s*(.*)$/m)
    if (m) return m[1].trim().replace(/^["']|["']$/g, '')
  }
  return undefined
}
const url = process.env.VITE_API_URL ?? fromEnvFiles()

if (mode === 'native') {
  const p = apiUrlProblem(url)
  if (p) die(`Android build refused.\n  ${p}\n\n  Example (Windows CMD):  set VITE_API_URL=https://api.yourcompany.in && npm run android:sync`)
  console.log(`✔ Android API base URL: ${new URL(url).origin}`)
} else if (mode === 'verify') {
  if (!dir || !fs.existsSync(dir)) die(`verify: directory "${dir}" not found`)
  const bad = []
  const walk = d => fs.readdirSync(d, { withFileTypes: true }).forEach(e => {
    const f = path.join(d, e.name)
    if (e.isDirectory()) return walk(f)
    if (!/\.(js|html|json|css|webmanifest)$/.test(e.name)) return
    const t = fs.readFileSync(f, 'utf8')
    if (/your-domain\.example|api\.example\.(com|org|net)|yourdomain/.test(t)) bad.push(f)
  })
  walk(dir)
  if (bad.length) die(`Placeholder API URL found in:\n  ${bad.join('\n  ')}`)
  if (url) { // the configured origin must really be inside the bundle
    const origin = new URL(url).origin; let found = false
    const w = d => fs.readdirSync(d, { withFileTypes: true }).forEach(e => { const f = path.join(d, e.name); if (e.isDirectory()) return w(f); if (e.name.endsWith('.js') && fs.readFileSync(f, 'utf8').includes(origin)) found = true })
    w(dir); if (!found) die(`The bundle in ${dir} does not contain ${origin}. It is stale — run the build again.`)
    console.log(`✔ ${dir}: no placeholder URLs, API origin ${origin} is baked in`)
  } else console.log(`✔ ${dir}: no placeholder URLs`)
} else die('usage: check-env.mjs native | verify <dir>')
