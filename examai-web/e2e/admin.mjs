// Browser test: separate admin login, role separation, system + settings pages (local fake data only).
import { createRequire } from 'module'
const { chromium, devices } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE || 'http://127.0.0.1:4173'
const browser = await chromium.launch(); let failed = 0
for (const [name, o] of [['desktop', { viewport: { width: 1280, height: 800 } }], ['phone', { ...devices['Pixel 5'] }]]) {
  const step = async (n, fn) => { try { await fn(); console.log(`PASS [${name}] ${n}`) } catch (e) { failed++; console.log(`FAIL [${name}] ${n}: ${e.message.split('\n')[0]}`) } }
  const fill = async (page, u, p) => { await page.getByLabel('Admin username').fill(u); await page.getByLabel('Password').fill(p); await page.getByRole('button', { name: 'Open Admin Panel' }).click() }
  let page = await (await browser.newContext(o)).newPage()
  await step('student is refused on admin login page', async () => {
    await page.goto(BASE + '/admin/login'); await fill(page, process.env.AI_USER, process.env.AI_PASS)
    await page.getByText(/administrator login/i).waitFor(); if (!page.url().endsWith('/admin/login')) throw new Error('moved') })
  await step('student has no tokens and /admin sends back to admin login', async () => {
    await page.goto(BASE + '/admin'); await page.waitForURL('**/admin/login') })
  await step('student sign-in works on normal page; no admin link; /admin blocked', async () => {
    await page.goto(BASE + '/login'); await page.getByLabel('Username').fill(process.env.AI_USER); await page.getByLabel('Password').fill(process.env.AI_PASS)
    await page.getByRole('button', { name: /log in/i }).click(); await page.waitForURL('**/app**')
    if (await page.getByText('Admin panel').count()) throw new Error('admin link visible')
    await page.goto(BASE + '/admin/system'); await page.waitForURL('**/app'); })
  page = await (await browser.newContext(o)).newPage()
  await step('administrator signs in on admin login', async () => {
    await page.goto(BASE + '/admin/login'); await fill(page, 'superadmin', 'Sup3r-Admin-Pass!'); await page.waitForURL(/\/admin$/); })
  await step('system health page', async () => {
    await page.goto(BASE + '/admin/system'); await page.getByText('Free-only mode').waitFor(); await page.getByText('ON', { exact: true }).first().waitFor() })
  await step('website settings: pause registration + announcement, student sees it', async () => {
    await page.goto(BASE + '/admin/settings'); await page.getByLabel(/Allow new student/).uncheck()
    await page.locator('textarea').fill('Mock test on Sunday'); await page.getByRole('button', { name: 'Save settings' }).click(); await page.getByText('Settings saved').waitFor()
    const p2 = await (await browser.newContext(o)).newPage(); await p2.goto(BASE + '/register'); await p2.getByText(/registrations are paused/).waitFor()
    await p2.goto(BASE + '/login'); await p2.getByLabel('Username').fill(process.env.AI_USER); await p2.getByLabel('Password').fill(process.env.AI_PASS); await p2.getByRole('button', { name: /log in/i }).click()
    await p2.waitForURL('**/app**'); await p2.getByText('Mock test on Sunday').waitFor() })
  await step('settings restored', async () => {
    await page.goto(BASE + '/admin/settings'); await page.getByLabel(/Allow new student/).check(); await page.locator('textarea').fill(''); await page.getByRole('button', { name: 'Save settings' }).click(); await page.getByText('Settings saved').waitFor() })
  await step('status page works', async () => { const p3 = await (await browser.newContext(o)).newPage(); await p3.goto(BASE + '/status'); await p3.getByText(/server is awake/).waitFor() })
}
await browser.close(); console.log(failed ? `${failed} FAILED` : 'ALL PASSED'); process.exit(failed ? 1 : 0)
