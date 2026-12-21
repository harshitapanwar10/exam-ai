// Shared rules for the API base URL of a NATIVE (Android) build. Returns an error string, or null when the URL is acceptable.
export function apiUrlProblem(raw) {
  const v = (raw ?? '').trim()
  if (!v) return 'VITE_API_URL is empty. A native build has no same-origin server, so it must be set to your public HTTPS API address.'
  let u
  try { u = new URL(v) } catch { return `VITE_API_URL "${v}" is not a valid URL.` }
  if (u.protocol !== 'https:') return `VITE_API_URL must use https:// (got "${u.protocol}//"). Android blocks cleartext traffic.`
  if (u.username || u.password) return 'VITE_API_URL must not contain credentials.'
  const h = u.hostname.toLowerCase()
  if (h === 'localhost' || h.endsWith('.localhost') || h === '[::1]' || h === '0.0.0.0') return `VITE_API_URL points to localhost ("${h}"), which on a phone is the phone itself, not your server.`
  if (/^[\d.]+$/.test(h) || h.startsWith('[')) return `VITE_API_URL uses an IP address ("${h}"). Use a domain name with a valid HTTPS certificate.`
  if (!h.includes('.')) return `VITE_API_URL host "${h}" is not a public domain name.`
  if (/\.(local|internal|lan|home|test|invalid|example)$/.test(h) || /(^|\.)example\.(com|org|net)$/.test(h) || h.includes('your-domain') || h.includes('yourdomain'))
    return `VITE_API_URL "${h}" is a placeholder/reserved name. Set your real production API domain.`
  return null
}
