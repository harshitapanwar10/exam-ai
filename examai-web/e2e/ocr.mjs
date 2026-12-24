// Browser test: upload SCANNED Hindi and SCANNED English PDFs through the real UI while the backend processes in a
// background thread (like Render Free). Usage: SCAN_HI=hi.pdf SCAN_EN=en.pdf BASE=... node e2e/ocr.mjs
import { createRequire } from 'module'
const { chromium } = createRequire(import.meta.url)('playwright')
const BASE = process.env.BASE || 'http://127.0.0.1:4173'
const U = process.env.ADMIN_USER || 'superadmin', P = process.env.ADMIN_PASS || 'Sup3r-Admin-Pass!'
const browser = await chromium.launch(); const page = await (await browser.newContext({ viewport: { width: 390, height: 844 } })).newPage()   // phone size
let failed = 0
async function upload(label, file, expectText) {
  try {
    await page.goto(BASE + '/app/upload'); await page.getByTestId('file-input').setInputFiles(file)
    await page.getByLabel('Paper title').fill(label + ' ' + Date.now()); await page.getByRole('button', { name: /Upload and extract/ }).click()
    await page.waitForURL(/\/app\/papers\/[0-9a-f-]{36}/)
    const sawProgress = await page.getByText(/this page updates automatically/).first().isVisible().catch(() => false)
    await page.getByText('questions found').waitFor({ timeout: 120000 })
    await page.locator('.q-card').first().waitFor({ timeout: 30000 })
    const n = await page.locator('.q-card').count(); const body = await page.locator('body').innerText()
    if (n !== 3) throw new Error('expected 3 questions, got ' + n)
    if (!body.includes(expectText)) throw new Error('expected text not found: ' + expectText)
    if (!/ocr extraction/.test(body)) throw new Error('not read by OCR')
    console.log('PASS', label, `(${n} questions, progress shown while working: ${sawProgress})`)
  } catch (e) { failed++; console.log('FAIL', label, '-', e.message.split('\n')[0]); await page.screenshot({ path: `${process.env.SHOTS || '.'}/FAIL-${label}.png` }) }
}
await page.goto(BASE + '/login'); await page.getByLabel('Username').fill(U); await page.getByLabel('Password').fill(P)
await page.getByRole('button', { name: 'Log in' }).click(); await page.waitForURL('**/app')
await upload('scanned-english', process.env.SCAN_EN, 'Rajasthan')
await upload('scanned-hindi', process.env.SCAN_HI, 'राजस्थान')
await browser.close(); console.log(failed ? `${failed} FAILED` : 'ALL PASSED'); process.exit(failed ? 1 : 0)
