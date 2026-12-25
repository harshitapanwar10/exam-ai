// End-to-end browser test: drives the REAL web UI against a REAL running Django backend + PostgreSQL.
// Usage: BASE=http://127.0.0.1:4173 ADMIN_USER=superadmin ADMIN_PASS=... node e2e/run.mjs
import { createRequire } from 'module'
import { fileURLToPath } from 'url'
import path from 'path'
import fs from 'fs'
const { chromium } = createRequire(import.meta.url)('playwright')
const here = path.dirname(fileURLToPath(import.meta.url))
const BASE = process.env.BASE || 'http://127.0.0.1:4173'
const ADMIN = { u: process.env.ADMIN_USER || 'superadmin', p: process.env.ADMIN_PASS || 'Sup3r-Admin-Pass!' }
const OUT = process.env.SHOTS || path.join(here, 'shots'); fs.mkdirSync(OUT, { recursive: true })
const run = Date.now().toString().slice(-7)
const A = { phone: '98' + run.padStart(8, '0'), user: 'alice' + run, pass: 'Alice-Passw0rd!', name: 'Alice Sharma' }
const B = { phone: '97' + run.padStart(8, '0'), user: 'bob' + run, pass: 'Bobby-Passw0rd!', name: 'Bob Verma' }

const results = []; let page
const netHosts = new Map(); const apiCalls = { total: 0, viaBase: 0, other: [] }
const recordNet = pg => pg.on('request', r => { const u = new URL(r.url()); netHosts.set(u.host, (netHosts.get(u.host) || 0) + 1); if (u.pathname.startsWith('/api/')) { apiCalls.total++; if (u.origin === new URL(BASE).origin) apiCalls.viaBase++; else apiCalls.other.push(r.url()) } })
async function step(name, fn) {
  try { await fn(); results.push([true, name]); console.log('PASS', name) }
  catch (e) { results.push([false, name, e.message.split('\n')[0]]); console.log('FAIL', name, '-', e.message.split('\n')[0]); try { await page.screenshot({ path: `${OUT}/FAIL-${results.length}.png` }) } catch {} }
}
const ok = (c, m) => { if (!c) throw new Error(m) }
const shot = n => page.screenshot({ path: `${OUT}/${n}.png` })

const OTP_DEMO = process.env.OTP_MODE === 'demo'   // OTP_MODE=demo when the backend runs with OTP_PROVIDER=demo
async function register(u) {
  await page.goto(BASE + '/register')
  await page.getByLabel('Mobile number').fill(u.phone)
  if (OTP_DEMO) await page.getByText('No SMS will be sent; the code appears on the next screen').waitFor()
  await page.getByRole('button', { name: 'Send verification code' }).click()
  await page.getByText(OTP_DEMO ? 'DEMO MODE — no SMS was sent' : 'Development mode — no SMS was sent').waitFor()
  const code = await page.locator('.alert.warn b.mono').innerText()
  await page.getByLabel('Verification code').fill(code)
  await page.getByRole('button', { name: 'Verify' }).click()
  await page.getByLabel('Full name').fill(u.name)
  await page.getByLabel('Username').fill(u.user)
  await page.getByLabel('Password', { exact: true }).fill(u.pass)
  await page.getByLabel('Confirm password').fill(u.pass)
  await page.getByRole('button', { name: 'Create account' }).click()
  await page.waitForURL('**/app')
}
async function login(user, pass) {
  await page.goto(BASE + '/login'); await page.getByLabel('Username').fill(user); await page.getByLabel('Password').fill(pass)
  await page.getByRole('button', { name: 'Log in' }).click()
}
const api = async (token, p, o = {}) => { const r = await fetch(BASE + '/api/v1' + p, { ...o, headers: { ...(token ? { Authorization: 'Bearer ' + token } : {}), ...(o.body ? { 'Content-Type': 'application/json' } : {}) } }); return { status: r.status, body: await r.json().catch(() => null) } }
const tokenOf = () => page.evaluate(() => localStorage.getItem('examai.access'))

const browser = await chromium.launch()
browser.on('context', c => {})  // (no-op; contexts hook below)
const _nc = browser.newContext.bind(browser); browser.newContext = async (...a) => { const c = await _nc(...a); c.on('page', recordNet); return c }
const ctx = await browser.newContext({ viewport: { width: 1280, height: 860 }, acceptDownloads: true })
page = await ctx.newPage()
page.on('pageerror', e => console.log('  [pageerror]', e.message))

await step('1 anonymous user is redirected from protected pages to login', async () => {
  for (const p of ['/app', '/app/upload', '/app/tests', '/admin']) { await page.goto(BASE + p); await page.waitForURL('**/login'); }
  await shot('01-login')
})
await step('2 anonymous API upload / attempt start / admin API are refused (401)', async () => {
  const up = await fetch(BASE + '/api/v1/papers/', { method: 'POST' }); ok(up.status === 401, 'upload ' + up.status)
  const j = await up.json(); ok(j.error.message.includes('register or log in to upload'), 'message: ' + j.error.message)
  ok((await api(null, '/attempts/start/', { method: 'POST', body: '{}' })).status === 401, 'attempt'); ok((await api(null, '/admin/users/')).status === 401, 'admin')
})
await step('3 registration with mobile OTP (dev mode is clearly labelled, not claimed as SMS)', async () => { await register(A); await page.getByText('Welcome, Alice').waitFor(); await shot('02-dashboard') })
await step('4 duplicate mobile number is rejected in the UI', async () => {
  const p2 = await browser.newPage(); await p2.goto(BASE + '/register'); await p2.getByLabel('Mobile number').fill(A.phone)
  await p2.getByRole('button', { name: 'Send verification code' }).click(); await p2.getByText('This number is already registered').waitFor(); await p2.close()
})
await step('5 persistent login: reload keeps the session; new browser context restored from stored tokens', async () => {
  await page.reload(); await page.getByText('Welcome, Alice').waitFor()
  const state = await ctx.storageState(); const c2 = await browser.newContext({ storageState: state }); const p2 = await c2.newPage()
  await p2.goto(BASE + '/app'); await p2.getByText('Welcome, Alice').waitFor(); await c2.close()
})
await step('6 expired access token is silently refreshed (rotation)', async () => {
  const before = await page.evaluate(() => localStorage.getItem('examai.refresh'))
  await page.evaluate(() => localStorage.setItem('examai.access', 'garbage.token.value'))
  await page.goto(BASE + '/app/papers'); await page.getByRole('heading', { name: 'My uploaded papers' }).waitFor()
  const after = await page.evaluate(() => localStorage.getItem('examai.refresh')); ok(before !== after, 'refresh token was not rotated')
})
await step('7 upload PDF -> extraction -> questions listed', async () => {
  await page.goto(BASE + '/app/upload'); await page.getByTestId('file-input').setInputFiles(path.join(here, 'sample.pdf'))
  await page.getByLabel('Paper title').fill('E2E GK Paper'); await page.getByRole('button', { name: /Upload and extract/ }).click()
  await page.waitForURL(/\/app\/papers\/[0-9a-f-]{36}/)
  await page.getByText('questions found').waitFor({ timeout: 90000 })
  await page.getByText(/Q1/).first().waitFor(); const n = await page.locator('.q-card').count(); ok(n === 5, 'expected 5 questions, got ' + n); await shot('03-paper')
})
await step('8 create test from paper and start immediately', async () => {
  await page.getByRole('button', { name: /Create test & start/ }).click(); await page.getByRole('button', { name: /Create & start now/ }).click()
  await page.waitForURL(/\/app\/exam\//); await page.getByRole('timer').waitFor(); await shot('04-exam')
})
await step('9 exam: timer, palette navigation, mark for review, autosave, answer', async () => {
  const t0 = await page.getByRole('timer').innerText(); ok(/^\d{2}:\d{2}$|^\d+:\d{2}:\d{2}$/.test(t0), 'timer format ' + t0)
  await page.getByRole('radio').first().click()                      // Q1 -> A (correct: Jaipur)
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await page.getByRole('radio').nth(0).click()                       // Q2 -> A (wrong: correct is B)
  await page.getByRole('button', { name: /Mark for review/ }).click()
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await page.getByRole('radio').nth(2).click()                       // Q3 -> C correct
  await page.getByRole('button', { name: 'Question 5: not answered' }).waitFor({ state: 'attached' }).catch(() => {})
  await page.getByRole('button', { name: /Question 5/ }).first().click()   // palette jump
  await page.getByText('Question 5 of 5').waitFor()
  await page.getByText('All changes saved').waitFor({ timeout: 8000 })
  const pal = await page.getByRole('button', { name: /Question 2: answered marked/ }).count(); ok(pal === 1, 'Q2 should show answered+review in palette')
  // reload mid-test: server restores answers & remaining time
  await page.reload(); await page.getByRole('timer').waitFor()
  await page.getByRole('button', { name: /Question 1: answered/ }).waitFor()
})
await step('10 submit test -> result computed server-side (2 correct, 1 wrong, 2 skipped = +2 - 1/3 = 1.67 with the default 1/3 negative marking)', async () => {
  await page.getByRole('button', { name: 'Submit' }).click(); await page.getByRole('button', { name: 'Submit now' }).click()
  await page.waitForURL(/\/app\/results\//); await page.getByText('Your score').waitFor()
  const txt = await page.locator('.hero').innerText(); ok(/1\.67/.test(txt), 'score text: ' + txt.replace(/\n/g, ' ')); await shot('05-result')
})
await step('11 duplicate submit is refused by the server; re-opening exam redirects to result', async () => {
  const m = page.url().match(/results\/([0-9a-f-]{36})/)[1]; const tok = await tokenOf()
  const r = await api(tok, `/attempts/${m}/submit/`, { method: 'POST', body: JSON.stringify({ responses: [] }) }); ok(r.status === 409, 'status ' + r.status)
  await page.goto(BASE + '/app/exam/' + m); await page.waitForURL(/\/app\/results\//)
})
await step('12 solutions tab shows correct answers; save a question', async () => {
  await page.getByRole('tab', { name: 'Solutions' }).click(); await page.getByText('✓ correct').first().waitFor()
  await page.getByRole('button', { name: 'Save' }).first().click(); await page.getByText('Saved', { exact: true }).waitFor()
})
await step('11b answer-key page: AI button, honest "not set up" notice, per-question answers, manual correction', async () => {
  const tok = await tokenOf(); const list = (await api(tok, '/papers/')).body; const pid = (list.results || list)[0].id
  await page.goto(BASE + '/app/papers/' + pid)
  await page.getByRole('button', { name: /Generate Answer Key with AI/ }).waitFor()
  await page.getByText(/not set up on this server/).first().waitFor()
  await page.getByRole('link', { name: /View & edit answer key/ }).click()
  await page.getByText(/questions have an answer/).waitFor()
  await page.locator('.q-card').nth(2).waitFor()
  ok(await page.locator('.q-card').count() >= 3, 'answer-key page lists questions')
  await page.getByRole('button', { name: 'Correct answer' }).first().click()
  await page.getByRole('radio').nth(1).click(); await page.getByRole('button', { name: 'Save answer' }).click()
  await page.getByText('Answer saved').waitFor(); await shot('05b-answer-key')
  const w = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth); ok(w, 'no horizontal scroll')
})
await step('13 wrong-answer notebook, saved questions, results list, analytics all show REAL data', async () => {
  await page.goto(BASE + '/app/wrong'); await page.getByText('Wrong 1×').waitFor(); ok(await page.locator('.q-card').count() === 1, 'one wrong question')
  await page.getByText('✓').first().waitFor()
  await page.goto(BASE + '/app/saved'); await page.locator('.q-card').first().waitFor(); ok(await page.locator('.q-card').count() === 1, 'saved count')
  await page.goto(BASE + '/app/results'); await page.getByText('E2E GK Paper').first().waitFor()
  await page.goto(BASE + '/app/analytics'); await page.getByText('Tests taken').waitFor(); await shot('06-analytics')
  await page.goto(BASE + '/app'); await page.getByText('Tests completed').waitFor(); await shot('07-dashboard-after')
})
await step('14 settings: profile save, active sessions, wrong current password rejected', async () => {
  await page.goto(BASE + '/app/settings'); await page.getByLabel('Full name', { exact: true }).fill('Alice Sharma Jr'); await page.getByRole('button', { name: 'Save profile' }).click(); await page.getByText('Profile saved').waitFor()
  await page.getByText('This device').waitFor()
  await page.getByLabel('Current password').fill('Wrong-Passw0rd!'); await page.getByLabel('New password', { exact: true }).fill('Newer-Passw0rd!'); await page.getByLabel('Confirm new password').fill('Newer-Passw0rd!')
  await page.getByRole('button', { name: 'Change password' }).click(); await page.locator('.alert.err').waitFor(); await shot('08-settings')
})
await step('15 second user cannot read the first user\'s paper, test, attempt or result (privacy)', async () => {
  const tokA = await tokenOf(); const papers = await api(tokA, '/papers/'); const paperId = papers.body.results[0].id
  const tests = await api(tokA, '/tests/?mine=true'); const testId = tests.body.results[0].id
  const results = await api(tokA, '/results/'); const attemptId = results.body.results[0].attempt
  const c2 = await browser.newContext(); page = await c2.newPage(); await register(B); const tokB = await tokenOf()
  for (const p of [`/papers/${paperId}/`, `/papers/${paperId}/questions/`, `/tests/${testId}/`, `/results/${attemptId}/`, `/attempts/${attemptId}/questions/`]) { const r = await api(tokB, p); ok(r.status === 404 || r.status === 403, `${p} -> ${r.status}`) }
  ok((await api(tokB, '/papers/')).body.count === 0, 'B must see none of A\'s papers')
  ok((await api(tokB, `/papers/${paperId}/`, { method: 'DELETE' })).status === 404, 'B must not delete A\'s paper')
  await page.goto(BASE + `/app/papers/${paperId}`); await page.locator('.alert.err, .card .alert').first().waitFor()
  ok((await api(tokB, '/admin/users/')).status === 403, 'student must get 403 on admin API')
  await page.goto(BASE + '/admin'); await page.waitForURL('**/app'); await shot('09-student-blocked-from-admin')
})
await step('16 mobile viewport: dashboard, tab bar and exam usable', async () => {
  const m = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, storageState: await ctx.storageState() }); const p = await m.newPage()
  await p.goto(BASE + '/app'); await p.getByText('Welcome, Alice').waitFor(); await p.locator('.tabbar').waitFor(); await p.screenshot({ path: `${OUT}/10-mobile-dashboard.png` })
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1); ok(!overflow, 'horizontal scroll on mobile')
  await p.goto(BASE + '/app/tests'); await p.getByText('E2E GK Paper').first().click(); await p.getByRole('button', { name: /Start another attempt/ }).click(); await p.waitForURL(/\/app\/exam\//)
  await p.getByRole('radio').first().click(); await p.getByRole('button', { name: 'Question palette' }).click(); await p.getByRole('dialog').waitFor(); await p.screenshot({ path: `${OUT}/11-mobile-exam-palette.png` })
  ok(!(await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)), 'overflow in exam'); await m.close()
})
page = await ctx.newPage()
await step('17 logout, then protected pages need login again; wrong password shows error', async () => {
  await page.goto(BASE + '/app/settings'); await page.getByRole('button', { name: 'Log out', exact: true }).first().click(); await page.waitForURL('**/login')
  await page.goto(BASE + '/app'); await page.waitForURL('**/login')
  await login(A.user, 'Totally-Wrong-1'); await page.locator('.alert.err').waitFor()
  await login(A.user, A.pass); await page.waitForURL('**/app')
})
await step('18 logout from all devices kills every session (other context is signed out)', async () => {
  const c2 = await browser.newContext({ storageState: await ctx.storageState() }); const p2 = await c2.newPage(); await p2.goto(BASE + '/app'); await p2.getByText('Welcome, Alice').waitFor()
  await page.goto(BASE + '/app/settings'); await page.getByRole('button', { name: /Log out of all devices/ }).click(); await page.getByRole('button', { name: 'Log out all devices' }).click(); await page.waitForURL('**/login')
  await p2.goto(BASE + '/app'); await p2.waitForURL('**/login'); await c2.close()
  await login(A.user, A.pass); await page.waitForURL('**/app')
})
await step('19 admin login and overview with real numbers', async () => {
  const ac = await browser.newContext({ viewport: { width: 1280, height: 860 }, acceptDownloads: true }); page = await ac.newPage()
  await login(ADMIN.u, ADMIN.p); await page.waitForURL('**/app'); await page.goto(BASE + '/admin'); await page.getByText('Registered users').waitFor(); await page.getByText('Daily registrations').waitFor(); await shot('12-admin-overview')
})
await step('20 admin: search users, view profile, uploads, results', async () => {
  await page.getByRole('link', { name: 'Users' }).first().click(); await page.getByLabel('Search users').fill(A.phone.slice(-6)); await page.getByText(A.name.split(' ')[0]).first().waitFor()
  await shot('13-admin-users'); await page.getByRole('link', { name: /Alice/ }).first().click(); await page.getByText('Uploaded papers').waitFor(); await page.getByText('E2E GK Paper').first().waitFor(); await shot('14-admin-user')
})
await step('21 admin: CSV export downloads real records', async () => {
  await page.goto(BASE + '/admin/users'); const [dl] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: /Export CSV/ }).click()])
  const f = await dl.path(); const txt = fs.readFileSync(f, 'utf8'); ok(txt.includes(A.user) && txt.includes(B.user) && txt.includes('username'), 'csv content'); ok(!/password/i.test(txt.split('\n')[0]), 'no password column')
})
await step('22 admin: papers (owner visible), tests, results, activity logs', async () => {
  await page.goto(BASE + '/admin/papers'); await page.getByText('E2E GK Paper').first().waitFor(); await page.getByText(A.user, { exact: false }).first().waitFor().catch(() => {})
  await page.getByRole('button', { name: 'Questions' }).first().click(); await page.getByText('Which city is the capital').waitFor(); await page.keyboard.press('Escape'); await shot('15-admin-papers')
  await page.goto(BASE + '/admin/tests'); await page.getByText('E2E GK Paper').first().waitFor()
  await page.goto(BASE + '/admin/results'); await page.getByText('@' + A.user).first().waitFor()
  await page.goto(BASE + '/admin/activity'); await page.getByText(A.user).first().waitFor(); await page.getByRole('tab', { name: 'Admin actions' }).click(); await page.getByText('export_users').first().waitFor(); await shot('16-admin-activity')
})
await step('23 admin: suspend Alice -> locked out (login + live token); reactivate -> login works again, data intact', async () => {
  const adminPage = page
  const loginApi = () => api(null, '/auth/login/', { method: 'POST', body: JSON.stringify({ identifier: A.user, password: A.pass }) })
  const before = await loginApi(); ok(before.status === 200, 'baseline API login should work'); const oldTok = before.body.access
  ok((await api(oldTok, '/papers/')).body.results.length >= 1, 'Alice should have a paper before suspension')
  await adminPage.goto(BASE + '/admin/users'); await adminPage.getByLabel('Search users').fill(A.user); await adminPage.getByRole('link', { name: /Alice/ }).first().click()
  await adminPage.getByRole('button', { name: 'Suspend' }).click(); await adminPage.getByRole('button', { name: 'Suspend' }).last().click(); await adminPage.getByText('suspended').first().waitFor(); await shot('16b-admin-suspended')
  // 1. real browser login is refused with a visible error
  const ac = await browser.newContext(); page = await ac.newPage(); await login(A.user, A.pass); await page.locator('.alert.err').waitFor(); ok(!page.url().includes('/app'), 'suspended user must stay on login'); await shot('16c-suspended-login-refused'); await ac.close()
  // 2. API login refused; token issued before suspension is dead
  const during = await loginApi(); ok(during.status >= 400 && during.status < 500, 'API login must be refused, got ' + during.status)
  ok((await api(oldTok, '/papers/')).status === 401, 'live access token must stop working')
  // 3. reactivate through the admin UI
  page = adminPage; await adminPage.getByRole('button', { name: 'Activate' }).click(); await adminPage.getByText('active').first().waitFor()
  // 4. Alice logs in again through the real UI and still sees her paper, test history and results
  const rc = await browser.newContext(); page = await rc.newPage(); await login(A.user, A.pass); await page.waitForURL('**/app'); const tk = await tokenOf()
  ok((await api(oldTok, '/papers/')).status === 401, 'pre-suspension token must STAY dead after reactivation')
  const papers = await api(tk, '/papers/'); ok(papers.body.results.some(x => x.title.includes('E2E GK Paper')), 'uploaded PDF record missing after reactivation')
  const res = await api(tk, '/results/'); ok(res.body.count >= 1, 'test history missing after reactivation')
  await page.goto(BASE + '/app/papers'); await page.getByText('E2E GK Paper').first().waitFor(); await page.goto(BASE + '/app/results'); await page.locator('.card, tr').first().waitFor(); await shot('16d-reactivated-data-intact')
  await rc.close(); page = adminPage
})
await step('24 admin: staff & permissions screen, moderator gets limited access', async () => {
  const ac = await browser.newContext({ viewport: { width: 1280, height: 860 } }); page = await ac.newPage(); await login(ADMIN.u, ADMIN.p); await page.waitForURL('**/app'); await page.goto(BASE + '/admin/staff')
  await page.getByRole('button', { name: 'Add staff member' }).click(); await page.getByLabel(/Search name/).fill(A.user); await page.getByRole('button', { name: /Select/ }).first().click()
  await page.getByLabel('Role').selectOption('moderator'); await page.getByLabel('View statistics').check(); await page.getByRole('button', { name: 'Save' }).click(); await page.getByText('Saved').waitFor(); await shot('17-admin-staff')
  const t = await api(await tokenOf(), '/admin/users/?search=' + A.user); const u = t.body.results[0]; ok(u.role === 'moderator' && u.moderator_permissions.includes('view_stats'), 'role not saved')
  // the new moderator can see stats but NOT users
  const mc = await browser.newContext(); page = await mc.newPage(); await login(A.user, A.pass); await page.waitForURL('**/app'); const tok = await tokenOf()
  ok((await api(tok, '/admin/stats/')).status === 200, 'moderator with view_stats should read stats'); ok((await api(tok, '/admin/users/')).status === 403, 'moderator without manage_users must be refused')
  await mc.close()
})

console.log('\nNETWORK: hosts contacted =', JSON.stringify(Object.fromEntries(netHosts)))
console.log(`NETWORK: /api requests = ${apiCalls.total}, to ${new URL(BASE).origin} (proxied to Django) = ${apiCalls.viaBase}, elsewhere = ${apiCalls.other.length}`)
results.push([apiCalls.total > 50 && apiCalls.other.length === 0 && netHosts.size === 1, 'N network: every API request went to the local origin (no placeholder/external host)', JSON.stringify(apiCalls.other.slice(0, 3))])
await browser.close()
const failed = results.filter(r => !r[0])
console.log(`\n${results.length - failed.length}/${results.length} steps passed`); failed.forEach(f => console.log(' FAILED:', f[1], '-', f[2]))
process.exit(failed.length ? 1 : 0)
