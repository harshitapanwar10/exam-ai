// Single place that talks to the Django API. Tokens live in localStorage (the only option inside a Capacitor WebView);
// the access token is short-lived (15 min) and silently renewed with the rotating refresh token.
import { Capacitor } from '@capacitor/core'
import { apiUrlProblem } from './apiurl'
const ORIGIN = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, '') ?? ''
export const API = `${ORIGIN}/api/v1`
/** Set only for a native (Android) build whose API address is unusable; the app then shows a clear error instead of failing silently. */
export const nativeConfigProblem: string | null = Capacitor.isNativePlatform() ? apiUrlProblem(ORIGIN) : null

const K = { access: 'examai.access', refresh: 'examai.refresh' }
const store = {
  get: (k: string) => { try { return localStorage.getItem(k) } catch { return null } },
  set: (k: string, v: string) => { try { localStorage.setItem(k, v) } catch { /* private mode */ } },
  del: (k: string) => { try { localStorage.removeItem(k) } catch { /* ignore */ } },
}
export const tokens = {
  access: () => store.get(K.access),
  refresh: () => store.get(K.refresh),
  set: (a: string, r?: string) => { store.set(K.access, a); if (r) store.set(K.refresh, r) },
  clear: () => { store.del(K.access); store.del(K.refresh) },
  has: () => !!store.get(K.refresh),
}

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: any) { super(message) }
  /** field -> first message, for forms */
  fieldErrors(): Record<string, string> {
    const out: Record<string, string> = {}
    const d = this.details
    if (d && typeof d === 'object') for (const [k, v] of Object.entries(d)) out[k] = Array.isArray(v) ? String(v[0]) : String(v)
    return out
  }
}

let onSessionExpired: () => void = () => {}
export const setSessionExpiredHandler = (fn: () => void) => { onSessionExpired = fn }

let refreshing: Promise<boolean> | null = null
async function refreshTokens(): Promise<boolean> {
  const refresh = tokens.refresh()
  if (!refresh) return false
  refreshing ??= (async () => {
    try {
      const r = await fetch(`${API}/auth/token/refresh/`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ refresh }) })
      if (!r.ok) return false
      const d = await r.json()
      tokens.set(d.access, d.refresh)
      return true
    } catch { return false }   // offline: keep tokens, the caller sees a network error
    finally { setTimeout(() => { refreshing = null }, 0) }
  })()
  return refreshing
}

async function toError(r: Response): Promise<ApiError> {
  let body: any = null
  try { body = await r.json() } catch { /* not json */ }
  const e = body?.error
  return new ApiError(r.status, e?.code ?? 'http_' + r.status, e?.message ?? r.statusText ?? 'Request failed', e?.details)
}

type Opts = { method?: string; body?: unknown; form?: FormData; query?: Record<string, any>; auth?: boolean; raw?: boolean }
/** Network failures are indistinguishable in the browser (offline, server asleep, wrong address, or CORS refusal) - name the address so it can be checked. */
function unreachableMessage(): string {
  let host = ''
  try { host = new URL(API, window.location.href).host } catch { /* ignore */ }
  return `Cannot reach the server${host ? ` (${host})` : ''}. Check your internet connection. If the internet is fine, the server may still be waking up (wait a minute and retry) or this website's address is not allowed by the server.`
}

export async function api<T = any>(path: string, o: Opts = {}): Promise<T> {
  if (nativeConfigProblem) throw new ApiError(0, 'config', `App configuration error: ${nativeConfigProblem}`)
  const qs = o.query ? '?' + new URLSearchParams(Object.entries(o.query).filter(([, v]) => v !== undefined && v !== null && v !== '').map(([k, v]) => [k, String(v)])).toString() : ''
  const send = () => {
    const h: Record<string, string> = {}
    const t = tokens.access()
    if (o.auth !== false && t) h.Authorization = `Bearer ${t}`
    if (o.body !== undefined) h['Content-Type'] = 'application/json'
    return fetch(`${API}${path}${qs}`, { method: o.method ?? (o.body !== undefined || o.form ? 'POST' : 'GET'), headers: h,
      body: o.form ?? (o.body !== undefined ? JSON.stringify(o.body) : undefined) })
  }
  let r: Response
  try { r = await send() } catch { throw new ApiError(0, 'network', unreachableMessage()) }
  if (r.status === 401 && o.auth !== false && tokens.refresh()) {
    if (await refreshTokens()) { try { r = await send() } catch { throw new ApiError(0, 'network', unreachableMessage()) } }
    else if (tokens.refresh()) { /* offline during refresh */ } else onSessionExpired()
    if (r.status === 401) { tokens.clear(); onSessionExpired() }
  }
  if (!r.ok) throw await toError(r)
  if (o.raw) return r as any
  if (r.status === 204) return undefined as T
  return r.json()
}

/** Authenticated file download (e.g. CSV export) -> triggers a browser save. */
export async function download(path: string, filename: string, query?: Record<string, any>) {
  const r: Response = await api(path, { raw: true, query })
  const blob = await r.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}

export type Page<T> = { count: number; next: string | null; previous: string | null; results: T[] }
