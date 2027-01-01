import { FormEvent, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api'
import { errMsg, fmtDate } from '../../lib/util'
import { Alert, Async, Badge, Btn, Field, PageHeader, useAsync, useToast } from '../../components/ui'

type Src = { id: string; title: string; kind: string; kind_label: string; priority: number; subject: string; exam: string; url: string; original_filename: string; has_file: boolean
  status: 'awaiting_file' | 'pending' | 'indexing' | 'ready' | 'partial' | 'failed'; error: string; warnings: string[]; page_count: number; pages_done: number; chunk_count: number; question_count: number; is_active: boolean; indexed_at: string | null; created_at: string }
type Resp = { results: Src[]; priorities: { kind: string; label: string; priority: number }[] }
type Hit = { book: string; chapter: string; page: number | null; priority: number; text: string }

export default function Library() {
  const toast = useToast(); const st = useAsync(() => api<Resp>('/admin/references/'))
  const busyNow = st.data?.results.some(r => r.status === 'pending' || r.status === 'indexing')
  useEffect(() => { if (!busyNow) return; const t = setInterval(st.reload, 4000); return () => clearInterval(t) }, [busyNow])   // live indexing progress
  const pick = useRef<HTMLInputElement>(null); const [target, setTarget] = useState('')
  const sendFile = async (file: File) => {
    try { const fd = new FormData(); fd.append('file', file); await api(`/admin/references/${target}/file/`, { form: fd }); toast('PDF received. Indexing started.', 'ok'); st.reload() } catch (x) { toast(errMsg(x), 'err') }
  }
  const [f, setF] = useState({ title: '', kind: 'admin_book', subject: '', exam: '', url: '' }); const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false); const [err, setErr] = useState(''); const [q, setQ] = useState(''); const [hits, setHits] = useState<Hit[] | null>(null)
  const add = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr('')
    try {
      const fd = new FormData(); Object.entries(f).forEach(([k, v]) => v && fd.append(k, v)); if (file) fd.append('file', file)
      await api('/admin/references/', { form: fd }); toast('Added. Indexing started.', 'ok'); setF({ title: '', kind: f.kind, subject: '', exam: '', url: '' }); setFile(null); st.reload()
    } catch (x) { setErr(errMsg(x)) } finally { setBusy(false) }
  }
  const act = async (fn: () => Promise<unknown>, ok: string) => { try { await fn(); toast(ok, 'ok'); st.reload() } catch (x) { toast(errMsg(x), 'err') } }
  const test = async () => { try { setHits((await api<{ results: Hit[] }>('/admin/references/search/', { query: { q } })).results) } catch (x) { toast(errMsg(x), 'err'); setHits(null) } }
  const badge = (s: Src) => s.status === 'ready' ? (s.is_active ? <Badge kind="ok">Active · fully indexed</Badge> : <Badge kind="gray">Indexed · switched off</Badge>) : s.status === 'failed' ? <Badge kind="bad">Failed</Badge> : s.status === 'awaiting_file' ? <Badge kind="warn">Waiting for PDF</Badge> : s.status === 'partial' ? <Badge kind="bad">Incomplete · not used</Badge> : <Badge kind="warn">{s.status === 'indexing' ? 'Indexing…' : 'Waiting'}</Badge>
  return <div className="stack"><PageHeader title="Reference library" sub="Books, previous-year papers, official answer keys and trusted pages. EXAMAI searches these BEFORE asking the AI, and shows the book name, chapter and page." actions={<Btn onClick={st.reload}>Refresh</Btn>} />
    <form className="card stack-sm" onSubmit={add}>
      <h3>Add a reference</h3>
      <Field label="Name (shown to students)" value={f.title} onChange={e => setF({ ...f, title: e.target.value })} required maxLength={300} />
      <label className="field"><span>Type (this sets the source priority)</span>
        <select className="input" value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}>{(st.data?.priorities ?? []).map(p => <option key={p.kind} value={p.kind}>{p.label}</option>)}</select></label>
      <div className="row" style={{ flexWrap: 'wrap', gap: '.6rem' }}>
        <Field label="Subject (optional)" value={f.subject} onChange={e => setF({ ...f, subject: e.target.value })} />
        <Field label="Exam / year (optional)" value={f.exam} onChange={e => setF({ ...f, exam: e.target.value })} /></div>
      <label className="field"><span>PDF file (up to 50 MB; text PDFs and Kruti Dev work best, scans are read with OCR)</span>
        <input className="input" type="file" accept="application/pdf,.pdf,.txt,.html" onChange={e => setFile(e.target.files?.[0] ?? null)} /></label>
      <Field label="…or a public link (a web page or a PDF address)" value={f.url} onChange={e => setF({ ...f, url: e.target.value })} placeholder="https://" />
      <div className="small muted">Only add material you are allowed to use. Previous-year papers and answer keys must print the questions with options and the answers (for example "Ans: B" or an answer-key table).</div>
      {err && <Alert kind="err">{err}</Alert>}
      <div><Btn variant="primary" busy={busy} type="submit">Add and index</Btn></div></form>
    <input ref={pick} type="file" accept="application/pdf,.pdf" hidden onChange={e => { const f = e.target.files?.[0]; e.target.value = ''; if (f && target) sendFile(f) }} />
    <Async state={st} empty={d => d.results.length === 0}>{d => <div className="stack-sm">{d.results.map(s => <div key={s.id} className="card">
      <div className="row spread"><div><b>{s.title}</b><div className="tiny muted">{s.kind_label}{s.subject && ` · ${s.subject}`}{s.exam && ` · ${s.exam}`}</div></div>
        <div className="pill-row">{badge(s)}<Badge kind="gray">Priority {s.priority}</Badge>{!s.is_active && s.status !== 'ready' && <Badge kind="gray">Not active</Badge>}</div></div>
      <div className="small" style={{ marginTop: '.3rem' }}>{s.status === 'ready' || s.status === 'partial' ? `${s.pages_done} of ${s.page_count} pages read · ${s.chunk_count} searchable passages${s.question_count ? ` · ${s.question_count} questions with answers` : ''}` : s.status === 'indexing' ? `Reading pages… ${s.pages_done}${s.page_count ? ` of ${s.page_count}` : ''}` : ''}
        {s.url && <> · <a href={s.url} target="_blank" rel="noopener noreferrer">link</a></>}{s.indexed_at && <span className="muted"> · indexed {fmtDate(s.indexed_at)}</span>}</div>
      {s.error && <Alert kind="err">{s.error}</Alert>}{s.warnings.map(w => <Alert key={w} kind="warn">{w}</Alert>)}
      <div className="row" style={{ gap: '.4rem', marginTop: '.5rem', flexWrap: 'wrap' }}>
        <Btn className="sm" variant="primary" onClick={() => { setTarget(s.id); pick.current?.click() }}>Upload PDF</Btn>
        {s.status !== 'awaiting_file' && <Btn className="sm" onClick={() => act(() => api(`/admin/references/${s.id}/reindex/`, { method: 'POST' }), 'Indexing again…')}>Re-index</Btn>}
        <Btn className="sm" onClick={() => act(() => api(`/admin/references/${s.id}/`, { method: 'PATCH', body: { is_active: !s.is_active } }), s.is_active ? 'Switched off' : 'Switched on')}>{s.is_active ? 'Switch off' : 'Switch on'}</Btn>
        <Btn className="sm" variant="danger" onClick={() => confirm(`Delete "${s.title}" from the library? Student papers and answers are not touched.`) && act(() => api(`/admin/references/${s.id}/`, { method: 'DELETE' }), 'Deleted')}>Delete</Btn></div></div>)}</div>}</Async>
    <div className="card stack-sm"><h3>Test the library</h3><div className="small muted">Type a question. This shows which book, chapter and page EXAMAI would find. Nothing is saved.</div>
      <div className="row" style={{ gap: '.5rem' }}><input className="input" aria-label="Test question" value={q} onChange={e => setQ(e.target.value)} placeholder="e.g. highest peak of Rajasthan" /><Btn onClick={test} disabled={q.trim().length < 3}>Search</Btn></div>
      {hits && (hits.length === 0 ? <Alert kind="warn">Nothing found in the library for this question.</Alert> : hits.map((h, i) => <div key={i} className="small"><b>{h.book}</b>{h.chapter && ` · ${h.chapter}`}{h.page ? ` · page ${h.page}` : ''} · priority {h.priority}<div className="muted" style={{ fontStyle: 'italic' }}>{h.text}</div></div>))}</div>
  </div>
}
