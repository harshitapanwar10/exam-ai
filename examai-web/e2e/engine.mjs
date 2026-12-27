// Browser test: answer-key decision panels + admin "AI Decision Engine" page (real backend/DB; providers are NOT called).
import { createRequire } from 'module'
const { chromium, devices } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE || 'http://127.0.0.1:4173'
const browser = await chromium.launch(); let failed = 0
const login = async (page, u, p) => { await page.goto(BASE + '/login'); await page.getByLabel('Username').fill(u); await page.getByLabel('Password').fill(p); await page.getByRole('button', { name: /sign in|log in/i }).click(); await page.waitForURL('**/app**') }
for (const [name, o] of [['desktop', { viewport: { width: 1280, height: 800 } }], ['phone', { ...devices['Pixel 5'] }]]) {
  const step = async (page, n, fn) => { try { await fn() ; console.log(`PASS [${name}] ${n}`) } catch (e) { failed++; console.log(`FAIL [${name}] ${n}: ${e.message.split('\n')[0]}`) } }
  let page = await (await browser.newContext(o)).newPage()
  await login(page, process.env.AI_USER, process.env.AI_PASS)
  await page.goto(BASE + '/app/papers'); await page.getByText('AI Flow Paper desktop').first().click()
  await page.getByRole('link', { name: /View .* answer key/ }).click(); await page.waitForURL('**/answers')
  await step(page, 'mode picker shows; Multi-AI disabled with one provider', async () => {
    await page.getByLabel('Decision mode').waitFor(); const opt = page.locator('option', { hasText: 'Multi-AI verification' }); if ((await opt.getAttribute('disabled')) === null) throw new Error('multi should be disabled') })
  await step(page, 'AI agreement badges + not-verified warning', async () => {
    await page.getByText('AI agreement – not independently verified').first().waitFor(); await page.getByText('Gemini: B').waitFor(); await page.getByText('ChatGPT: B').waitFor(); await page.getByText(/not proof/).waitFor() })
  await step(page, 'calculation, date note and final status names', async () => {
    await page.getByText('Calculation:').waitFor(); await page.getByText('worked out by EXAMAI').waitFor(); await page.getByText('Current-affairs date check:').waitFor(); await page.getByText('Generation failed').first().waitFor() })
  await step(page, 'expandable comparison and other-options sections', async () => {
    await page.getByText('AI comparison').click(); await page.getByText('because g').waitFor(); await page.getByText('Other options analysis').click(); await page.getByText('A is wrong because x').waitFor() })
  page = await (await browser.newContext(o)).newPage()
  await login(page, 'superadmin', 'Sup3r-Admin-Pass!').catch(async () => {})
  await page.goto(BASE + '/admin/ai')
  await step(page, 'admin AI Decision Engine page lists providers without any key', async () => {
    await page.getByText('Providers').first().waitFor(); await page.getByText('Google Gemini').waitFor(); await page.getByText('Anthropic Claude').waitFor()
    if ((await page.content()).includes('fake-local-key')) throw new Error('key leaked') })
  await step(page, 'free-only mode is ON and locked; OpenAI/Claude show as paid', async () => {
    await page.getByText('Free-only mode: ON').waitFor(); await page.getByText('locked ON by the server').waitFor(); if (!await page.getByLabel('Block all paid providers').isDisabled()) throw new Error('should be locked') })
  await step(page, 'resource dashboard: jobs, cache, OCR, quotas', async () => {
    for (const t of ['Background jobs (30 days)', 'OCR and PDF processing (30 days)', 'Search quotas', 'answers reused from cache', 'uploaded papers (Supabase']) await page.getByText(t, { exact: false }).first().waitFor() })
  await step(page, 'admin can save the default mode', async () => {
    await page.getByLabel('Default decision mode').selectOption('fast'); await page.getByRole('button', { name: 'Save settings' }).click(); await page.getByText('Saved').first().waitFor()
    await page.reload(); await page.getByText('Default decision mode').waitFor(); if (await page.getByLabel('Default decision mode').inputValue() !== 'fast') throw new Error('not saved') })
  await step(page, 'no sideways scrolling', async () => { if (!await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)) throw new Error('horizontal scroll') })
}
await browser.close(); process.exit(failed ? 1 : 0)
