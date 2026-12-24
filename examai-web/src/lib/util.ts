export const fmtDate = (s?: string | null) => s ? new Date(s).toLocaleString(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—'
export const fmtDay = (s?: string | null) => s ? new Date(s).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '—'
export const fmtDuration = (sec: number) => { const m = Math.floor(sec / 60), s = sec % 60; return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}m ${String(s).padStart(2, '0')}s` }
export const clock = (sec: number) => { const s = Math.max(0, sec); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60); return (h ? `${h}:` : '') + `${String(m).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}` }
export const pct = (v?: string | number | null) => v == null ? '—' : `${Number(v).toFixed(1).replace(/\.0$/, '')}%`
export const bytes = (n: number) => n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`
/** Question/option text in the reader's preferred language, falling back to whichever exists. */
export const pick = (o: { text_en?: string; text_hi?: string }, lang: 'en' | 'hi' | 'both' = 'both') =>
  lang === 'hi' ? (o.text_hi || o.text_en || '') : lang === 'en' ? (o.text_en || o.text_hi || '') : [o.text_hi, o.text_en].filter(Boolean).join('  /  ')
export const errMsg = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong')
export const statusLabel = (s: string) => s.replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase())

/** Marks for display: 0.333333 -> "1/3", 1.000000 -> "1", 0.25 -> "0.25". */
export const fmtMarks = (v: string | number | null | undefined) => {
  const n = Number(v); if (!isFinite(n)) return String(v ?? '')
  if (Math.abs(Math.abs(n) - 1 / 3) < 1e-4) return (n < 0 ? '−' : '') + '1/3'
  return String(Number(n.toFixed(2)))
}
