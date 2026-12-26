import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, Eraser, Grid3x3, List, Save } from 'lucide-react'
import { api, Page } from '../../lib/api'
import { Paper, Question } from '../../lib/types'
import { errMsg } from '../../lib/util'
import { Alert, Async, Btn, PageHeader, useAsync, useToast } from '../../components/ui'

type Marks = Record<string, string | null>   // question id -> chosen bubble (null = cleared)

async function loadAll(id: string): Promise<Question[]> {
  const out: Question[] = []
  for (let page = 1; page < 50; page++) {
    const r = await api<Page<Question>>(`/papers/${id}/questions/`, { query: { page, page_size: 100, ordering: 'question_number' } })
    out.push(...r.results)
    if (!r.next) break
  }
  return out
}
const draftKey = (id: string) => `examai:omr:${id}`
const readDraft = (id: string): Marks => { try { return JSON.parse(localStorage.getItem(draftKey(id)) || '{}') } catch { return {} } }
const writeDraft = (id: string, m: Marks) => { try { localStorage.setItem(draftKey(id), JSON.stringify(m)) } catch { /* private mode */ } }

export default function OmrPage() {
  const { id = '' } = useParams(); const toast = useToast(); const nav = useNavigate()
  const paper = useAsync(() => api<Paper>(`/papers/${id}/`), [id])
  const qs = useAsync(() => loadAll(id), [id])
  return <div className="stack">
    <PageHeader title="OMR answer sheet" sub={<Async state={paper}>{p => <>{p.title}</>}</Async>}
      actions={<Link className="btn" to={`/app/papers/${id}`}><ArrowLeft size={16} />Back to paper</Link>} />
    <Async state={qs}>{list => <Sheet id={id} list={list} toast={toast} done={() => nav(`/app/papers/${id}`)} />}</Async>
  </div>
}

function Sheet({ id, list, toast, done }: { id: string; list: Question[]; toast: (m: string, k?: any) => void; done: () => void }) {
  // what the server already holds as *manual* answers
  const saved = useMemo<Marks>(() => Object.fromEntries(list.filter(q => q.answer?.answer_source === 'manual' && q.answer.correct_option).map(q => [q.id, q.answer!.correct_option])), [list])
  const [marks, setMarks] = useState<Marks>(() => ({ ...saved, ...readDraft(id) }))
  const [view, setView] = useState<'sheet' | 'one'>('sheet'); const [cur, setCur] = useState(0)
  const [busy, setBusy] = useState(false); const [msg, setMsg] = useState(''); const [err, setErr] = useState('')
  const base = useRef<Marks>(saved)             // last state known to be on the server

  const current = (qid: string) => (qid in marks ? marks[qid] : saved[qid]) ?? null
  const dirty = useCallback((m: Marks) => Object.fromEntries(Object.entries(m).filter(([q, v]) => (v ?? null) !== (base.current[q] ?? null))), [])
  const pending = Object.keys(dirty(marks)).length
  const answered = list.filter(q => current(q.id)).length

  const flush = useCallback(async (m: Marks, quiet = false) => {
    const changed = dirty(m)
    if (!Object.keys(changed).length) { if (!quiet) setMsg('Nothing new to save.'); return true }
    setBusy(true); setErr('')
    try {
      const r = await api<{ saved: number; cleared: number; errors: { reason: string }[] }>(`/papers/${id}/manual-answers/`, { body: { answers: changed } })
      base.current = { ...base.current, ...changed }
      Object.keys(changed).forEach(k => { if (changed[k] === null) delete base.current[k] })
      writeDraft(id, {}); setMsg(`Saved ${new Date().toLocaleTimeString()}${r.errors?.length ? ` · ${r.errors.length} skipped` : ''}`)
      return true
    } catch (e: any) { setErr(errMsg(e)); return false } finally { setBusy(false) }
  }, [id, dirty])

  // draft survives refresh; autosave 2s after the last tap
  useEffect(() => { writeDraft(id, dirty(marks)) }, [marks, id, dirty])
  useEffect(() => {
    if (!pending) return
    const t = setTimeout(() => { flush(marks, true) }, 2000)
    return () => clearTimeout(t)
  }, [marks, pending, flush])

  const choose = (q: Question, label: string) => setMarks(m => ({ ...m, [q.id]: current(q.id) === label ? null : label }))
  const clearAll = () => { if (!window.confirm('Clear every answer you entered on this sheet?')) return; setMarks(Object.fromEntries(list.map(q => [q.id, null]))) }

  const row = (q: Question, i: number) => {
    const labels = q.options.map(o => o.label)
    const val = current(q.id)
    return <div className={`omr-row${val ? ' done' : ''}`} key={q.id} role="radiogroup" aria-label={`Question ${q.question_number ?? i + 1}`}>
      <b className="omr-no">{q.question_number ?? i + 1}</b>
      <div className="omr-bubbles">{labels.length === 0 && <span className="muted tiny">no options</span>}
        {labels.map(l => <button key={l} type="button" role="radio" aria-checked={val === l} className={`omr-bubble${val === l ? ' on' : ''}`} onClick={() => choose(q, l)}>{l}</button>)}
      </div>
      <button type="button" className="omr-x" aria-label={`Clear question ${q.question_number ?? i + 1}`} disabled={!val} onClick={() => setMarks(m => ({ ...m, [q.id]: null }))}><Eraser size={14} /></button>
    </div>
  }
  const q1 = list[cur]
  const pct = list.length ? Math.round(answered / list.length * 100) : 0
  return <>
    <div className="card stack" style={{ gap: '.6rem' }}>
      <div className="row spread" style={{ flexWrap: 'wrap' }}>
        <div><b>{answered}</b> answered · <b>{list.length - answered}</b> unanswered · {list.length} questions</div>
        <div className="row" style={{ gap: '.4rem' }}>
          <Btn className="sm" variant={view === 'sheet' ? 'primary' : undefined} onClick={() => setView('sheet')}><Grid3x3 size={15} />OMR sheet</Btn>
          <Btn className="sm" variant={view === 'one' ? 'primary' : undefined} onClick={() => setView('one')}><List size={15} />One by one</Btn>
        </div>
      </div>
      <div className="omr-progress" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${pct}%` }} /></div>
      <div className="muted small">Tap a bubble to mark it; tap it again to un-mark. Only the options a question really has are shown. {pending ? `${pending} change(s) waiting to save…` : msg}</div>
      {err && <Alert kind="err">{err}</Alert>}
    </div>
    {view === 'sheet'
      ? <div className="card omr-sheet">{list.map(row)}</div>
      : q1 && <div className="card stack">
        <div className="row spread"><b>Question {q1.question_number ?? cur + 1} of {list.length}</b></div>
        <p style={{ whiteSpace: 'pre-wrap' }}>{q1.text_en || q1.text_hi}</p>
        {q1.options.map(o => <button key={o.label} type="button" role="radio" aria-checked={current(q1.id) === o.label} className={`omr-opt${current(q1.id) === o.label ? ' on' : ''}`} onClick={() => choose(q1, o.label)}>
          <span className={`omr-bubble${current(q1.id) === o.label ? ' on' : ''}`}>{o.label}</span><span>{o.text_en || o.text_hi}</span></button>)}
        <div className="row spread">
          <Btn disabled={cur === 0} onClick={() => setCur(c => c - 1)}>Previous</Btn>
          <Btn disabled={cur >= list.length - 1} onClick={() => setCur(c => c + 1)}>Next</Btn>
        </div>
      </div>}
    <div className="card row omr-actions" style={{ flexWrap: 'wrap' }}>
      <Btn variant="primary" busy={busy} onClick={async () => { if (await flush(marks)) toast('Answers saved', 'ok') }}><Save size={16} />Save answers</Btn>
      <Btn busy={busy} onClick={async () => { if (await flush(marks)) done() }}>Save and return</Btn>
      <Btn className="ghost" onClick={clearAll}><Eraser size={16} />Clear all</Btn>
    </div>
  </>
}
