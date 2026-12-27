// Browser test of the OMR answer sheet (real backend + real DB; no AI involved). Needs a paper named "AI Flow Paper <device>".
import { createRequire } from 'module'
const { chromium, devices } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE || 'http://127.0.0.1:4173'
const browser = await chromium.launch(); let failed = 0
for (const [name, o] of [['desktop', { viewport: { width: 1280, height: 800 } }], ['phone', { ...devices['Pixel 5'] }]]) {
  const page = await (await browser.newContext(o)).newPage()
  const step = async (n, fn) => { try { await fn(); console.log(`PASS [${name}] ${n}`) } catch (e) { failed++; console.log(`FAIL [${name}] ${n}: ${e.message.split('\n')[0]}`) } }
  await page.goto(BASE + '/login'); await page.getByLabel('Username').fill(process.env.AI_USER); await page.getByLabel('Password').fill(process.env.AI_PASS)
  await page.getByRole('button', { name: /sign in|log in/i }).click(); await page.waitForURL('**/app**')
  await page.goto(BASE + '/app/papers'); await page.getByText('AI Flow Paper ' + name).first().click()
  await page.getByRole('link', { name: /OMR answer sheet/ }).click(); await page.waitForURL('**/omr')
  const rows = page.locator('.omr-row'); await rows.first().waitFor()
  page.on('dialog', d => d.accept())
  await page.getByRole('button', { name: /Clear all/ }).click(); await page.getByRole('button', { name: /Save answers/ }).click(); await page.getByText(/Saved \d|Nothing new/).first().waitFor()   // start from a clean sheet (re-runnable)
  await step('bubbles only for options that exist', async () => {
    const n = await rows.count(); for (let i = 0; i < n; i++) { const b = await rows.nth(i).locator('.omr-bubble').allInnerTexts(); if (b.length < 2 || b.length > 5 || b.includes('E') && b.length === 4) throw new Error('bad bubbles ' + b) } })
  await step('select one, switch, only one stays on', async () => {
    await rows.first().getByRole('radio', { name: 'B' }).click(); await rows.first().getByRole('radio', { name: 'C' }).click()
    if (await rows.first().locator('.omr-bubble.on').count() !== 1) throw new Error('not exclusive')
    await page.getByText(/1 answered/).waitFor() })
  await step('Save answers persists across reload', async () => {
    await page.getByRole('button', { name: /Save answers/ }).click(); await page.getByText(/Saved \d/).waitFor(); await page.reload(); await rows.first().waitFor()
    if (await rows.first().getByRole('radio', { name: 'C' }).getAttribute('aria-checked') !== 'true') throw new Error('C not kept') })
  await step('unsaved draft survives refresh', async () => {
    await rows.nth(1).getByRole('radio', { name: 'A' }).click(); await page.reload(); await rows.first().waitFor()
    if (await rows.nth(1).getByRole('radio', { name: 'A' }).getAttribute('aria-checked') !== 'true') throw new Error('draft lost') })
  await step('unmark, view toggle, no horizontal scroll', async () => {
    await rows.first().getByRole('radio', { name: 'C' }).click(); await page.getByRole('button', { name: /One by one/ }).click()
    await page.getByText(/Question \d+ of/).waitFor(); await page.getByRole('button', { name: /OMR sheet/ }).click(); await rows.first().waitFor()
    if (!await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)) throw new Error('horizontal scroll') })
  await step('Save and return goes back to the paper', async () => { await page.getByRole('button', { name: /Save and return/ }).click(); await page.waitForURL(u => !u.href.endsWith('/omr')) })
}
await browser.close(); process.exit(failed ? 1 : 0)
