// Browser test of the AI answer-key flow against a LOCAL FAKE OpenAI-style server (the network hop to a real provider is the only
// simulated part). Usage: BASE=http://127.0.0.1:4173 AI_USER=aitester AI_PASS=... SHOTS=/tmp/x node e2e/ai.mjs   (device: DESKTOP=1 or default phone)
import { createRequire } from 'module'
const { chromium, devices } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE || 'http://127.0.0.1:4173', OUT = process.env.SHOTS || '/tmp/ai-shots'
import fs from 'fs'; fs.mkdirSync(OUT, { recursive: true })
const browser = await chromium.launch()
let failed = 0
for (const [name, ctxOpts] of [['desktop', { viewport: { width: 1280, height: 800 } }], ['phone', { ...devices['Pixel 5'] }]]) {
  const ctx = await browser.newContext(ctxOpts); const page = await ctx.newPage()
  const step = async (n, fn) => { try { await fn(); console.log(`PASS [${name}] ${n}`) } catch (e) { failed++; console.log(`FAIL [${name}] ${n}: ${e.message.split('\n')[0]}`); await page.screenshot({ path: `${OUT}/FAIL-${name}.png` }) } }
  const noScroll = async () => { const ok = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1); if (!ok) throw new Error('horizontal scroll') }
  await page.goto(BASE + '/login'); await page.getByLabel('Username').fill(process.env.AI_USER); await page.getByLabel('Password').fill(process.env.AI_PASS)
  await page.getByRole('button', { name: /sign in|log in/i }).click(); await page.waitForURL('**/app**')
  await page.goto(BASE + '/app/papers'); await page.getByText('AI Flow Paper ' + name).first().click()
  await step('paper page shows button and NO "not set up" warning when a key is configured', async () => {
    await page.getByRole('button', { name: /Generate Answer Key with AI/ }).waitFor()
    if (await page.getByText(/not set up on this server/).count()) throw new Error('unexpected not-set-up warning')
    await page.getByText(/0 of 4 questions have an answer/).waitFor(); await noScroll()
  })
  await step('create-test dialog warns that there are no answers yet and defaults to 1/3, bilingual', async () => {
    await page.getByRole('button', { name: /Create test/ }).click()
    await page.getByText(/no answers yet/).waitFor()
    const sel = await page.locator('select').filter({ hasText: '1/3 mark' }).inputValue(); if (sel !== '0.333333') throw new Error('neg ' + sel)
    await page.locator('[aria-label="Close"], [aria-label="close"]').first().click().catch(() => page.keyboard.press('Escape'))
    await page.getByText('Create a test from this paper').waitFor({ state: 'hidden', timeout: 3000 })
  })
  await step('press Generate -> job runs -> answers appear with explanations', async () => {
    await page.getByRole('button', { name: /Generate Answer Key with AI/ }).click()
    await page.getByText(/(\d) of 4 questions have an answer/).first().waitFor()
    await page.getByText(/[3] of 4 questions have an answer/).waitFor({ timeout: 30000 })
    await page.getByRole('link', { name: /View & edit answer key/ }).click()
    await page.getByText('Why:').first().waitFor()
    await page.getByText('Needs manual check').first().waitFor()
    await page.getByText(/AI suggestion – unverified/).first().waitFor()
    await page.getByText(/No source link/).first().waitFor()             // this provider returns no search sources -> no links are invented
    await noScroll(); await page.screenshot({ path: `${OUT}/${name}-answer-key.png` })
  })
  await step('unsure question was NOT given an invented answer', async () => {
    const card = page.locator('.q-card', { hasText: 'National bird' }); await card.getByText('No answer').waitFor()
  })
  await step('regenerate selected (one question) works', async () => {
    await page.locator('.q-card', { hasText: 'Capital of Rajasthan' }).getByRole('checkbox').check()
    const wait = page.waitForResponse(r => r.url().includes('/generate-answers/')); await page.getByRole('button', { name: /Generate for selected \(1\)/ }).click()
    const rq = await wait; if (rq.status() !== 202 || !JSON.parse(rq.request().postData()).question_ids?.length) throw new Error('selected request wrong')
  })
  await step('retry missing / failed works', async () => {
    await page.getByRole('button', { name: /Retry missing/ }).waitFor(); await page.waitForTimeout(3500)
    const [resp] = await Promise.all([page.waitForResponse(r => r.url().includes('/generate-answers/') && r.request().method() === 'POST'), page.getByRole('button', { name: /Retry missing/ }).click()])
    if (resp.status() !== 202) throw new Error('retry returned ' + resp.status())
    const body = JSON.parse(resp.request().postData() || '{}'); if (body.only_missing !== true) throw new Error('only_missing not sent')
  })
  await ctx.close()
}
await browser.close(); console.log(failed ? `${failed} FAILED` : 'ALL AI STEPS PASSED'); process.exit(failed ? 1 : 0)
