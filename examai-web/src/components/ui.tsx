import { createContext, ReactNode, useId, useCallback, useContext, useEffect, useRef, useState, ButtonHTMLAttributes, InputHTMLAttributes } from 'react'
import { Inbox, X } from 'lucide-react'
import { errMsg } from '../lib/util'

// ---------- toasts
type T = { id: number; msg: string; kind: '' | 'ok' | 'err' }
const ToastCtx = createContext<(msg: string, kind?: 'ok' | 'err') => void>(() => {})
export const useToast = () => useContext(ToastCtx)
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<T[]>([])
  const push = useCallback((msg: string, kind: 'ok' | 'err' | '' = '') => {
    const id = Date.now() + Math.random()
    setItems(x => [...x, { id, msg, kind }]); setTimeout(() => setItems(x => x.filter(i => i.id !== id)), 4200)
  }, [])
  return <ToastCtx.Provider value={push as any}>{children}<div className="toasts" role="status" aria-live="polite">{items.map(i => <div key={i.id} className={`toast ${i.kind}`}>{i.msg}</div>)}</div></ToastCtx.Provider>
}

// ---------- primitives
export const Spinner = () => <span className="spinner" aria-label="Loading" />
export function Loading({ text = 'Loading…' }: { text?: string }) {
  const [slow, setSlow] = useState(false)
  useEffect(() => { const t = setTimeout(() => setSlow(true), 6000); return () => clearTimeout(t) }, [])
  return <div className="empty"><Spinner /><div className="small" style={{ marginTop: '.6rem' }}>{text}</div>
    {slow && <div className="small muted" style={{ marginTop: '.6rem', maxWidth: 340 }}>Still working… the free server sleeps when nobody uses it and can take about a minute to wake up. <a href="/status">Check status</a></div>}</div>
}
export function Empty({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return <div className="empty">{icon ?? <Inbox size={40} />}<h3>{title}</h3><div className="small">{children}</div></div>
}
export function Btn({ busy, children, variant, className = '', ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { busy?: boolean; variant?: 'primary' | 'danger' | 'ghost' }) {
  return <button {...p} disabled={p.disabled || busy} className={`btn ${variant ?? ''} ${className}`}>{busy && <Spinner />}{children}</button>
}
export function Field({ label, error, hint, id, ...p }: InputHTMLAttributes<HTMLInputElement> & { label: string; error?: string; hint?: string }) {
  // The hint/error live OUTSIDE the <label>, so the control's accessible name is exactly `label`
  // (screen readers and tests get a clean name); they are linked with aria-describedby instead.
  const uid = useId(); const fid = id ?? uid; const note = `${fid}-note`
  return <div className="field"><label className="flabel" htmlFor={fid}>{label}</label>
    <input {...p} id={fid} aria-invalid={!!error || undefined} aria-describedby={error || hint ? note : undefined} className={`input ${error ? 'err' : ''} ${p.className ?? ''}`} />
    {error ? <div id={note} className="err-text">{error}</div> : hint ? <div id={note} className="hint">{hint}</div> : null}</div>
}
export const Badge = ({ kind = '', children }: { kind?: 'ok' | 'bad' | 'warn' | 'gray' | ''; children: ReactNode }) => <span className={`badge ${kind}`}>{children}</span>
export const Alert = ({ kind = 'info', children }: { kind?: 'info' | 'warn' | 'err' | 'ok'; children: ReactNode }) => <div className={`alert ${kind}`} role={kind === 'err' ? 'alert' : undefined}>{children}</div>
export const Bar = ({ value }: { value: number }) => <div className="bar"><i style={{ width: `${Math.max(0, Math.min(100, value))}%` }} /></div>
export function PageHeader({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return <div className="row spread" style={{ marginBottom: '1.1rem' }}><div><h1>{title}</h1>{sub && <div className="muted">{sub}</div>}</div>{actions && <div className="row">{actions}</div>}</div>
}
export function Stat({ icon, value, label }: { icon: ReactNode; value: ReactNode; label: string }) {
  return <div className="card stat"><div className="ico">{icon}</div><div><b>{value}</b><span>{label}</span></div></div>
}
export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: { id: T; label: string }[] }) {
  return <div className="tabs" role="tablist">{items.map(i => <button key={i.id} role="tab" aria-selected={value === i.id} className={value === i.id ? 'on' : ''} onClick={() => onChange(i.id)}>{i.label}</button>)}</div>
}
export function Modal({ title, onClose, children, sheet }: { title: string; onClose: () => void; children: ReactNode; sheet?: boolean }) {
  useEffect(() => { const k = (e: KeyboardEvent) => e.key === 'Escape' && onClose(); window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k) }, [onClose])
  return <div className={sheet ? 'sheet-bg' : 'modal-bg'} onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <div className={sheet ? 'sheet' : 'modal'} role="dialog" aria-modal="true" aria-label={title}>
      <div className="row spread" style={{ marginBottom: '.6rem' }}><h2 style={{ margin: 0 }}>{title}</h2><button className="btn ghost sm" onClick={onClose} aria-label="Close"><X size={18} /></button></div>{children}</div></div>
}
export function Pager({ page, count, size, onPage }: { page: number; count: number; size: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(count / size)); if (pages <= 1) return null
  return <div className="row spread" style={{ marginTop: '.8rem' }}><span className="small muted">{count} total</span>
    <div className="row"><Btn className="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</Btn><span className="small">Page {page} / {pages}</span><Btn className="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</Btn></div></div>
}

/** Confirmation dialog for destructive actions; `typed` makes the user re-type a value (used for account deletion). */
export function Confirm({ title, children, confirmLabel = 'Confirm', danger, typed, onConfirm, onClose }:
  { title: string; children: ReactNode; confirmLabel?: string; danger?: boolean; typed?: string; onConfirm: (typed: string) => Promise<void>; onClose: () => void }) {
  const [v, setV] = useState(''); const [busy, setBusy] = useState(false); const [err, setErr] = useState('')
  const go = async () => { setBusy(true); setErr(''); try { await onConfirm(v); onClose() } catch (e) { setErr(errMsg(e)) } finally { setBusy(false) } }
  return <Modal title={title} onClose={onClose}><div className="stack-sm">{children}
    {typed !== undefined && <Field label={`Type "${typed}" to confirm`} value={v} onChange={e => setV(e.target.value)} autoFocus />}
    {err && <Alert kind="err">{err}</Alert>}
    <div className="row" style={{ justifyContent: 'flex-end', marginTop: '.8rem' }}><Btn onClick={onClose}>Cancel</Btn>
      <Btn variant={danger ? 'danger' : 'primary'} busy={busy} disabled={typed !== undefined && v.trim().toLowerCase() !== typed.toLowerCase()} onClick={go}>{confirmLabel}</Btn></div></div></Modal>
}

// ---------- data loading
export function useAsync<T>(fn: () => Promise<T>, deps: any[] = []) {
  const [data, setData] = useState<T | null>(null); const [error, setError] = useState<string>(''); const [loading, setLoading] = useState(true)
  const seq = useRef(0)
  const run = useCallback(() => {
    const my = ++seq.current; setLoading(true); setError('')
    fn().then(d => { if (my === seq.current) setData(d) }).catch(e => { if (my === seq.current) setError(errMsg(e)) }).finally(() => { if (my === seq.current) setLoading(false) })
  }, deps) // eslint-disable-line
  useEffect(run, [run])
  return { data, error, loading, reload: run, setData }
}
export function Async<T>({ state, children, empty }: { state: { data: T | null; error: string; loading: boolean; reload: () => void }; children: (d: T) => ReactNode; empty?: (d: T) => boolean | undefined }) {
  if (state.loading && !state.data) return <Loading />
  if (state.error) return <div className="card"><Alert kind="err">{state.error}</Alert><Btn className="sm" onClick={state.reload} style={{ marginTop: '.6rem' }}>Try again</Btn></div>
  if (!state.data) return null
  return <>{children(state.data)}</>
}
export function useDebounced<T>(v: T, ms = 350) { const [d, setD] = useState(v); useEffect(() => { const t = setTimeout(() => setD(v), ms); return () => clearTimeout(t) }, [v, ms]); return d }
