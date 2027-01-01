// Browser test: administrator adds a PDF to the Reference library, it is indexed, searchable; students cannot see the page.
import { createRequire } from 'module'
import fs from 'node:fs'
const { chromium, devices } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE || 'http://127.0.0.1:4173'
const browser = await chromium.launch(); let failed = 0
for (const [name, o] of [['desktop', { viewport: { width: 1280, height: 800 } }], ['phone', { ...devices['Pixel 5'] }]]) {
  const step = async (n, fn) => { try { await fn(); console.log(`PASS [${name}] ${n}`) } catch (e) { failed++; console.log(`FAIL [${name}] ${n}: ${e.message.split('\n')[0]}`) } }
  const page = await (await browser.newContext(o)).newPage()
  await page.goto(BASE + '/admin/login'); await page.getByLabel('Admin username').fill('superadmin'); await page.getByLabel('Password').fill('Sup3r-Admin-Pass!')
  await page.getByRole('button', { name: 'Open Admin Panel' }).click(); await page.waitForURL(/\/admin$/)
  const title = `E2E Book ${name} ${Date.now()}`
  await step('add a PDF book, it becomes Ready with pages and passages', async () => {
    await page.goto(BASE + '/admin/library'); await page.getByLabel('Name (shown to students)').fill(title)
    await page.locator('input[type=file]').setInputFiles(process.env.PDF)
    await page.getByRole('button', { name: 'Add and index' }).click()
    await page.getByText('Added. Indexing started.').waitFor(); await page.getByText(title).first().waitFor()
    await page.getByText(/4 pages · \d+ searchable passages/).first().waitFor() })
  await step('library search shows book, chapter and page', async () => {
    await page.getByLabel('Test question').fill('highest peak of Rajasthan'); await page.getByRole('button', { name: 'Search' }).click()
    await page.getByText(/page 2/).first().waitFor(); await page.getByText(/Chapter 1/).first().waitFor() })
  await step('switch off then delete', async () => {
    const card = page.locator('.card', { hasText: title }).first()
    await card.getByRole('button', { name: 'Switch off' }).click(); await page.getByText('Switched off').first().waitFor()
    page.once('dialog', d => d.accept()); await card.getByRole('button', { name: 'Delete' }).click(); await page.getByText('Deleted').waitFor() })
  const sp = await (await browser.newContext(o)).newPage()
  await step('students cannot open the library page', async () => {
    await sp.goto(BASE + '/login'); await sp.getByLabel('Username').fill(process.env.AI_USER); await sp.getByLabel('Password').fill(process.env.AI_PASS)
    await sp.getByRole('button', { name: /log in/i }).click(); await sp.waitForURL('**/app**'); await sp.goto(BASE + '/admin/library'); await sp.waitForURL('**/app') })
}
await browser.close(); console.log(failed ? `${failed} FAILED` : 'ALL PASSED'); process.exit(failed ? 1 : 0)
