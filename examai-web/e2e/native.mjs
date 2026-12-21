// "Native-mode" check of the Android bundle. It cannot prove the APK works (no Android SDK / device here); it proves that the
// bundle built for Capacitor, when it believes it runs inside the Android WebView (window.androidBridge present),
//   * uses hash routes, * talks ONLY to the configured HTTPS API origin, * keeps sessions across app restarts,
//   * runs the whole student flow at phone size, and * refuses to run with a bad API address.
// The HTTPS API host in NATIVE_API is a STAND-IN used only so the bundle has an https address to call. No traffic ever leaves
// this machine for it: Playwright intercepts those requests and forwards them to the local Django server. Browser CORS is therefore
// NOT exercised here (it is checked separately with a preflight request against Django — see the README).
//   NATIVE_DIST=<dist built with VITE_API_URL=$NATIVE_API> NATIVE_API=https://api.mysite.in BAD_DIST=<dist built without a URL> node e2e/native.mjs
import { createRequire } from 'node:module'
const { chromium, devices } = createRequire(import.meta.url)('playwright')
import http from 'node:http'; import fs from 'node:fs'; import path from 'node:path'; import { fileURLToPath } from 'node:url'
const here = path.dirname(fileURLToPath(import.meta.url))
const DIST = process.env.NATIVE_DIST, API = process.env.NATIVE_API, BAD_DIST = process.env.BAD_DIST, DJANGO = process.env.DJANGO || 'http://127.0.0.1:8000'
const OUT = process.env.SHOTS || path.join(here, 'shots-native'); fs.mkdirSync(OUT, { recursive: true })
if (!DIST || !API) { console.error('set NATIVE_DIST and NATIVE_API'); process.exit(2) }
const mime = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json', '.woff2': 'font/woff2', '.webmanifest': 'application/manifest+json' }
const serve = (dir, port) => new Promise(res => { const s = http.createServer((q, r) => { let f = path.join(dir, decodeURIComponent(q.url.split('?')[0])); if (!fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(dir, 'index.html'); r.writeHead(200, { 'Content-Type': mime[path.extname(f)] || 'application/octet-stream' }); fs.createReadStream(f).pipe(r) }).listen(port, '127.0.0.1', () => res(s)) })
const run = String(Date.now()).slice(-8)
const U = { phone: '96' + run, user: 'native' + run, pass: 'Nativ3-Passw0rd!', name: 'Nitin Native' }
const results = []; const hosts = new Map(); const apiReq = { n: 0, other: [] }
const step = async (n, fn) => { try { await fn(); results.push([true, n]); console.log('PASS', n) } catch (e) { results.push([false, n]); console.log('FAIL', n, '-', e.message.split('\n')[0]); try { await page.screenshot({ path: `${OUT}/FAIL-${results.length}.png` }) } catch {} } }
const ok = (c, m) => { if (!c) throw new Error(m) }
const s1 = await serve(DIST, 4180); const s2 = BAD_DIST ? await serve(BAD_DIST, 4181) : null
const browser = await chromium.launch()
const phone = { ...devices['Pixel 7'], serviceWorkers: 'block' }
async function nativeCtx(storageState) {
  const c = await browser.newContext({ ...phone, storageState })
  await c.addInitScript(() => { window.androidBridge = { postMessage() {} } })       // Capacitor detects the Android WebView through this
  await c.route(API + '/**', async route => {
    const req = route.request(), target = req.url().replace(API, DJANGO)
    if (req.method() === 'POST' && /\/api\/v1\/papers\/$/.test(new URL(req.url()).pathname)) {
      // Chromium does not expose the bytes of a File inside multipart bodies to Playwright, so rebuild the same upload from the sample file.
      const fields = Object.fromEntries((req.postData() ?? '').matchAll(/name="(title|is_previous_year)"\r\n\r\n([^\r]*)/g).map(m => [m[1], m[2]]))
      const fd = new FormData(); fd.append('files', new Blob([fs.readFileSync(path.join(here, 'sample.pdf'))], { type: 'application/pdf' }), 'sample.pdf'); for (const [k, v] of Object.entries(fields)) fd.append(k, v)
      const r = await fetch(target, { method: 'POST', headers: { Authorization: req.headers()['authorization'] ?? '' }, body: fd })
      return route.fulfill({ status: r.status, contentType: 'application/json', body: await r.text() })
    }
    await route.fulfill({ response: await route.fetch({ url: target }) })
  })
  c.on('request', r => { const u = new URL(r.url()); hosts.set(u.host, (hosts.get(u.host) || 0) + 1); if (u.pathname.startsWith('/api/')) { apiReq.n++; if (u.origin !== API) apiReq.other.push(r.url()) } })
  return c
}
const B = 'http://127.0.0.1:4180'
let ctx = await nativeCtx(); let page = await ctx.newPage(); if (process.env.DEBUG_NET) { page.on('console', m => m.type() === 'error' && console.log('   [console]', m.text().slice(0, 160))); page.on('requestfailed', r => console.log('   [reqfailed]', r.method(), r.url(), r.failure()?.errorText)) }
let _unused = null; page.on('pageerror', e => console.log('  [pageerror]', e.message))
const noOverflow = async p => ok(!(await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)), 'horizontal overflow at ' + p.url())

await step('N1 app detects the Android WebView: hash routing, unauthenticated -> login', async () => {
  ok(await page.evaluate(() => !!window.androidBridge), 'bridge'); await page.goto(B + '/#/app'); await page.waitForURL('**/#/login'); await noOverflow(page); await page.screenshot({ path: OUT + '/n1-login.png' })
})
await step('N2 registration with mobile OTP (development banner shown; no SMS claimed)', async () => {
  await page.goto(B + '/#/register'); await page.getByLabel('Mobile number').fill(U.phone); await page.getByRole('button', { name: 'Send verification code' }).click()
  await page.getByText('Development mode — no SMS was sent').waitFor(); const code = await page.locator('.alert.warn b.mono').innerText()
  await page.getByLabel('Verification code').fill(code); await page.getByRole('button', { name: 'Verify' }).click()
  await page.getByLabel('Full name').fill(U.name); await page.getByLabel('Username').fill(U.user); await page.getByLabel('Password', { exact: true }).fill(U.pass); await page.getByLabel('Confirm password').fill(U.pass)
  await page.getByRole('button', { name: 'Create account' }).click(); await page.waitForURL('**/#/app'); await page.getByText('Welcome, Nitin').waitFor(); await noOverflow(page); await page.screenshot({ path: OUT + '/n2-dashboard.png' })
})
await step('N3 persistent authentication: app "restart" (new WebView, same storage) stays signed in', async () => {
  const st = await ctx.storageState(); await page.close(); await ctx.close()
  ctx = await nativeCtx(st); page = await ctx.newPage(); await page.goto(B + '/#/app'); await page.getByText('Welcome, Nitin').waitFor()
})
await step('N4 expired access token refreshed silently inside the native bundle', async () => {
  const before = await page.evaluate(() => localStorage.getItem('examai.refresh')); await page.evaluate(() => localStorage.setItem('examai.access', 'bad.token.value'))
  await page.reload(); await page.getByRole('heading', { name: 'Welcome, Nitin' }).or(page.getByText('Welcome, Nitin')).first().waitFor()
  await page.waitForFunction(b => localStorage.getItem('examai.refresh') !== b, before, { timeout: 10000 }).catch(() => { throw new Error('refresh token was not rotated') })
})
await step('N5 PDF chosen through the file input (stand-in for the Android picker) -> upload -> extraction', async () => {
  await page.goto(B + '/#/app/upload'); const inp = page.getByTestId('file-input'); ok((await inp.getAttribute('accept') || '').includes('pdf'), 'accept attr: ' + await inp.getAttribute('accept'))
  await inp.setInputFiles(path.join(here, 'sample.pdf')); await page.getByLabel('Paper title').fill('Native GK Paper'); await noOverflow(page)
  await page.getByRole('button', { name: /Upload and extract/ }).click(); await page.waitForURL(/#\/app\/papers\/[0-9a-f-]{36}/); await page.getByText('questions found').waitFor({ timeout: 90000 })
  await page.locator('.q-card').first().waitFor(); ok(await page.locator('.q-card').count() === 5, 'expected 5 questions'); await noOverflow(page); await page.screenshot({ path: OUT + '/n5-paper.png' })
})
await step('N6 start test: timer runs, palette sheet + next/previous navigation, answers autosave', async () => {
  await page.getByRole('button', { name: /Create test & start/ }).click(); await page.getByRole('button', { name: /Create & start now/ }).click(); await page.waitForURL(/#\/app\/exam\//)
  const t = page.getByRole('timer'); await t.waitFor(); const a = await t.innerText(); await page.waitForTimeout(2300); const b = await t.innerText(); ok(a !== b, `timer not ticking (${a} -> ${b})`)
  await page.getByRole('radio').first().click(); await page.getByRole('button', { name: 'Next', exact: true }).click(); await page.getByText('Question 2 of 5').waitFor()
  await page.getByRole('radio').nth(1).click(); await page.getByRole('button', { name: /^Prev/ }).click(); await page.getByText('Question 1 of 5').waitFor()
  await page.getByText('All changes saved').waitFor({ timeout: 8000 }); await noOverflow(page); await page.screenshot({ path: OUT + '/n6-exam.png' })
  await page.reload(); await page.getByRole('timer').waitFor()
  await page.getByRole('button', { name: 'Question palette' }).click(); await page.getByRole('button', { name: /Question 1: answered/ }).waitFor(); await page.getByRole('button', { name: /Question 2: answered/ }).waitFor(); await page.screenshot({ path: OUT + '/n6-palette.png' }); await page.keyboard.press('Escape')
})
await step('N7 submit -> result screen (server-computed 2.0: Q1 right, Q2 right)', async () => {
  await page.getByRole('button', { name: 'Submit' }).click(); await page.getByRole('button', { name: 'Submit now' }).click(); await page.waitForURL(/#\/app\/results\//)
  await page.getByText('Your score').waitFor(); const txt = await page.locator('.hero').innerText(); ok(/\b2(\.0+)?\b/.test(txt), txt); await noOverflow(page); await page.screenshot({ path: OUT + '/n7-result.png' })
  await page.getByRole('tab', { name: 'Solutions' }).click(); await page.getByText(/✓ correct|✗ wrong|correct/).first().waitFor()
})
await step('N8 other screens fit a phone: analytics, notebook, settings, leaderboard', async () => {
  for (const r of ['analytics', 'wrong', 'saved', 'settings', 'leaderboard', 'tests', 'papers']) { await page.goto(B + '/#/app/' + r); await page.waitForTimeout(700); await noOverflow(page) }
})
await step('N9 logout clears tokens; protected route needs login again', async () => {
  await page.goto(B + '/#/app/settings'); await page.getByRole('button', { name: 'Log out', exact: true }).first().click(); await page.waitForURL('**/#/login')
  ok((await page.evaluate(() => localStorage.getItem('examai.refresh'))) === null, 'refresh token still stored'); await page.goto(B + '/#/app'); await page.waitForURL('**/#/login')
})
await step('N10 every API request in the native bundle went to the configured HTTPS origin only', async () => {
  ok(apiReq.n > 25, 'few api calls: ' + apiReq.n); ok(apiReq.other.length === 0, 'foreign API hosts: ' + apiReq.other.slice(0, 3)); console.log('   hosts:', JSON.stringify(Object.fromEntries(hosts)), ' api requests:', apiReq.n)
})
if (s2) await step('N11 a native bundle built WITHOUT a valid API address refuses to run and says why', async () => {
  const c = await browser.newContext(phone); await c.addInitScript(() => { window.androidBridge = { postMessage() {} } }); const p = await c.newPage()
  const calls = []; p.on('request', r => { if (r.url().includes('/api/')) calls.push(r.url()) })
  await p.goto('http://127.0.0.1:4181/#/login'); await p.getByText('EXAMAI is not configured').waitFor(); ok(calls.length === 0, 'it still called the API'); await p.screenshot({ path: OUT + '/n11-misconfigured.png' }); await c.close()
})
await browser.close(); s1.close(); s2?.close()
const f = results.filter(r => !r[0]); console.log(`\n${results.length - f.length}/${results.length} native-mode steps passed`); process.exit(f.length ? 1 : 0)
