// Runtime twin of scripts/apiurl.mjs: a native app must talk to a public HTTPS API, never localhost / cleartext / a placeholder.
export function apiUrlProblem(raw: string | undefined): string | null {
  const v = (raw ?? '').trim()
  if (!v) return 'The app was built without an API address (VITE_API_URL).'
  let u: URL
  try { u = new URL(v) } catch { return `The API address "${v}" is not a valid URL.` }
  const h = u.hostname.toLowerCase()
  if (u.protocol !== 'https:') return 'The API address must use https://.'
  if (h === 'localhost' || h.endsWith('.localhost') || /^[\d.]+$/.test(h) || h.startsWith('[') || !h.includes('.')) return `The API address "${h}" is not a public domain name.`
  if (/\.(local|internal|lan|home|test|invalid|example)$/.test(h) || /(^|\.)example\.(com|org|net)$/.test(h) || h.includes('your-domain')) return `The API address "${h}" is a placeholder.`
  return null
}
