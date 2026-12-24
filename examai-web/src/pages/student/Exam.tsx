import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { ChevronLeft, ChevronRight, Flag, Grid3x3, Send, Eraser, WifiOff } from 'lucide-react'
import { api, ApiError } from '../../lib/api'
import { Attempt, ExamQuestion } from '../../lib/types'
import { clock, errMsg, fmtMarks } from '../../lib/util'
import { Alert, Btn, Loading, Modal, useToast } from '../../components/ui'

type R = { sel: string | null; marked: boolean; spent: number }
type Lang = 'en' | 'hi' | 'both'

export default function Exam() {
  const { attemptId } = useParams(); const nav = useNavigate(); const toast = useToast()
  const [attempt, setAttempt] = useState<Attempt | null>(null); const [qs, setQs] = useState<ExamQuestion[]>([]); const [err, setErr] = useState('')
  const [resp, setResp] = useState<Record<string, R>>({}); const [cur, setCur] = useState(0); const [visited, setVisited] = useState<Set<string>>(new Set())
  const [left, setLeft] = useState(0); const [lang, setLang] = useState<Lang>('both'); const [palette, setPalette] = useState(false); const [confirm, setConfirm] = useState(false)
  const [submitting, setSubmitting] = useState(false); const [saveState, setSaveState] = useState<'saved' | 'saving' | 'offline'>('saved')
  const endAt = useRef(0); const dirty = useRef<Set<string>>(new Set()); const done = useRef(false); const respRef = useRef(resp); respRef.current = resp

  // ---- load (resumes an in-progress attempt exactly where it was left; finished attempts go to the result)
  useEffect(() => {
    api<{ attempt: Attempt; questions: ExamQuestion[] }>(`/attempts/${attemptId}/questions/`).then(d => {
      if (d.attempt.status !== 'in_progress') return nav(`/app/results/${attemptId}`, { replace: true })
      setAttempt(d.attempt); setQs(d.questions); endAt.current = Date.now() + d.attempt.remaining_seconds * 1000; setLeft(d.attempt.remaining_seconds)
      const r: Record<string, R> = {}; const v = new Set<string>()
      d.questions.forEach(q => { r[q.test_question] = { sel: q.response.selected_option || null, marked: q.response.marked_for_review, spent: q.response.time_spent_seconds }
        if (q.response.selected_option || q.response.marked_for_review || q.response.time_spent_seconds) v.add(q.test_question) })
      setResp(r); setVisited(new Set([...v, d.questions[0]?.test_question]))
    }).catch(e => { if (e instanceof ApiError && (e.status === 409 || e.status === 404)) nav(`/app/results/${attemptId}`, { replace: true }); else setErr(errMsg(e)) })
  }, [attemptId, nav])

  const items = (ids: string[]) => ids.map(id => ({ test_question: id, selected_option: respRef.current[id]?.sel ?? null, marked_for_review: !!respRef.current[id]?.marked, time_spent_seconds: Math.floor(respRef.current[id]?.spent ?? 0) }))

  const submit = useCallback(async (auto = false) => {
    if (done.current) return; done.current = true; setSubmitting(true)
    try {
      await api(`/attempts/${attemptId}/submit/`, { body: { responses: items(qs.map(q => q.test_question)) } })
      nav(`/app/results/${attemptId}`, { replace: true })
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) return nav(`/app/results/${attemptId}`, { replace: true })   // already submitted / auto-submitted by the server
      done.current = false; setSubmitting(false); setConfirm(false); toast(errMsg(e) + (auto ? '' : ' — your answers are kept, try again.'), 'err')
    }
  }, [attemptId, qs, nav, toast]) // eslint-disable-line

  // ---- countdown driven by the server's remaining_seconds (device clock changes can't extend the test)
  useEffect(() => {
    if (!attempt) return
    const t = setInterval(() => {
      const s = Math.max(0, Math.round((endAt.current - Date.now()) / 1000)); setLeft(s)
      const id = qs[cur]?.test_question
      if (id) setResp(r => ({ ...r, [id]: { ...(r[id] ?? { sel: null, marked: false, spent: 0 }), spent: (r[id]?.spent ?? 0) + 1 } }))
      if (s === 0) submit(true)
    }, 1000)
    return () => clearInterval(t)
  }, [attempt, cur, qs, submit])

  // ---- autosave: shortly after a change, and as a periodic safety net
  const flush = useCallback(async () => {
    if (done.current || (dirty.current.size === 0)) return
    const ids = [...dirty.current]; setSaveState('saving')
    try {
      const d = await api<{ remaining_seconds: number }>(`/attempts/${attemptId}/save/`, { body: { responses: items(ids) } })
      ids.forEach(i => dirty.current.delete(i)); setSaveState('saved'); endAt.current = Date.now() + d.remaining_seconds * 1000
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) { done.current = true; nav(`/app/results/${attemptId}`, { replace: true }) } else setSaveState('offline')
    }
  }, [attemptId, nav]) // eslint-disable-line
  useEffect(() => { const t = setInterval(() => { const id = qs[cur]?.test_question; if (id) dirty.current.add(id); flush() }, 15000); return () => clearInterval(t) }, [flush, qs, cur])
  useEffect(() => { const h = (e: BeforeUnloadEvent) => { if (!done.current) { e.preventDefault(); e.returnValue = '' } }; window.addEventListener('beforeunload', h); return () => window.removeEventListener('beforeunload', h) }, [])

  const q = qs[cur]; const get = (id: string): R => resp[id] ?? { sel: null, marked: false, spent: 0 }
  const change = (id: string, patch: Partial<R>) => { setResp(r => ({ ...r, [id]: { ...get(id), ...patch } })); dirty.current.add(id); setSaveState('saving'); clearTimeout((change as any).t); (change as any).t = setTimeout(flush, 900) }
  const go = (i: number) => { if (i < 0 || i >= qs.length) return; dirty.current.add(qs[cur].test_question); setCur(i); setVisited(v => new Set(v).add(qs[i].test_question)); setPalette(false); flush() }
  const state = (id: string) => { const r = get(id); return r.sel ? (r.marked ? 'answered_marked' : 'answered') : r.marked ? 'marked' : visited.has(id) ? 'not_answered' : 'not_visited' }
  const counts = useMemo(() => { const c: Record<string, number> = { answered: 0, answered_marked: 0, marked: 0, not_answered: 0, not_visited: 0 }; qs.forEach(x => { c[state(x.test_question)]++ }); return c }, [qs, resp, visited]) // eslint-disable-line

  if (err) return <div className="auth-wrap"><div className="auth-card"><Alert kind="err">{err}</Alert><Btn className="block" onClick={() => nav('/app/tests')} style={{ marginTop: '1rem' }}>Back to tests</Btn></div></div>
  if (!attempt || !q) return <Loading text="Loading your test…" />
  const r = get(q.test_question)
  const Pal = () => <><div className="pal">{qs.map((x, i) => <button key={x.test_question} className={`${state(x.test_question)} ${i === cur ? 'current' : ''}`} onClick={() => go(i)} aria-label={`Question ${i + 1}: ${state(x.test_question).replace('_', ' ')}`}>{i + 1}</button>)}</div>
    <div className="legend" style={{ marginTop: '.8rem' }}>
      <span><i style={{ background: 'var(--ok)' }} />Answered ({counts.answered})</span><span><i style={{ background: '#7c3aed' }} />Answered + review ({counts.answered_marked})</span>
      <span><i style={{ background: '#ede9fe', border: '1px solid #c4b5fd' }} />Review ({counts.marked})</span><span><i style={{ background: 'var(--bad-bg)', border: '1px solid #fecaca' }} />Not answered ({counts.not_answered})</span>
      <span><i style={{ background: '#fff', border: '1px solid var(--line)' }} />Not visited ({counts.not_visited})</span></div></>

  return <div className="exam">
    <header className="exam-top">
      <div className="grow" style={{ overflow: 'hidden' }}><b style={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{attempt.test_title}</b>
        <span className="tiny muted">Question {cur + 1} of {qs.length} · {saveState === 'saving' ? 'Saving…' : saveState === 'offline' ? '' : 'All changes saved'}{saveState === 'offline' && <span style={{ color: 'var(--bad)' }}><WifiOff size={12} /> Not saved — will retry</span>}</span></div>
      <select className="input" style={{ width: 'auto', minHeight: 36, padding: '.2rem .5rem' }} value={lang} onChange={e => setLang(e.target.value as Lang)} aria-label="Language"><option value="both">हिं + En</option><option value="en">English</option><option value="hi">हिंदी</option></select>
      <div className={`timer ${left <= 300 ? 'low' : ''}`} role="timer" aria-label="Time left">{clock(left)}</div>
      <Btn className="sm" onClick={() => setPalette(true)} style={{ display: 'none' }} id="pal-btn" aria-label="Question palette"><Grid3x3 size={16} /></Btn>
      <style>{`@media(max-width:900px){#pal-btn{display:inline-flex!important}}`}</style>
    </header>
    <div className="exam-body">
      <div className="card stack" key={q.test_question}>
        <div className="row spread"><span className="badge">Q{cur + 1}</span><span className="small muted">+{fmtMarks(q.marks)} / −{fmtMarks(q.negative_marks)}</span></div>
        <div className="qtext">{lang === 'hi' ? (q.text_hi || q.text_en) : lang === 'en' ? (q.text_en || q.text_hi) : <>{q.text_hi}{q.text_hi && q.text_en ? '\n' : ''}{q.text_en}</>}</div>
        <div role="radiogroup" aria-label="Options">{q.options.map(o => <button key={o.label} role="radio" aria-checked={r.sel === o.label} className={`opt ${r.sel === o.label ? 'sel' : ''}`} onClick={() => change(q.test_question, { sel: o.label })}>
          <span className="lab">{o.label}</span><span>{lang === 'hi' ? (o.text_hi || o.text_en) : lang === 'en' ? (o.text_en || o.text_hi) : [o.text_hi, o.text_en].filter(Boolean).join('  /  ')}</span></button>)}</div>
        <div className="row"><Btn className="sm" onClick={() => change(q.test_question, { sel: null })} disabled={!r.sel}><Eraser size={15} />Clear</Btn>
          <Btn className="sm" onClick={() => change(q.test_question, { marked: !r.marked })} style={r.marked ? { background: '#ede9fe', borderColor: '#c4b5fd', color: '#6d28d9' } : undefined}><Flag size={15} />{r.marked ? 'Marked for review' : 'Mark for review'}</Btn></div>
      </div>
      <aside className="card palette-side" style={{ alignSelf: 'start', position: 'sticky', top: 76 }}><h3>Question palette</h3><Pal /></aside>
    </div>
    <footer className="exam-foot">
      <div className="row"><Btn onClick={() => go(cur - 1)} disabled={cur === 0}><ChevronLeft size={18} />Prev</Btn>
        <Btn onClick={() => { if (!r.marked) change(q.test_question, { marked: true }); go(cur + 1) }} disabled={cur === qs.length - 1} className="hide-sm"><Flag size={15} />Mark &amp; next</Btn></div>
      <div className="row"><Btn onClick={() => go(cur + 1)} disabled={cur === qs.length - 1}>Next<ChevronRight size={18} /></Btn>
        <Btn variant="primary" onClick={() => { flush(); setConfirm(true) }}><Send size={16} />Submit</Btn></div>
    </footer>
    {palette && <Modal sheet title="Question palette" onClose={() => setPalette(false)}><Pal /></Modal>}
    {confirm && <Modal title="Submit test?" onClose={() => !submitting && setConfirm(false)}><div className="stack-sm">
      <div className="grid g2" style={{ gap: '.5rem' }}>{[['Answered', counts.answered + counts.answered_marked], ['Not answered', counts.not_answered + counts.not_visited], ['Marked for review', counts.marked + counts.answered_marked]].map(([k, v]) => <div key={k as string} className="card flat center"><b style={{ fontSize: '1.4rem' }}>{v}</b><div className="small muted">{k}</div></div>)}</div>
      <p className="small muted">You cannot change answers after submitting. Time left: {clock(left)}.</p>
      <div className="row" style={{ justifyContent: 'flex-end' }}><Btn onClick={() => setConfirm(false)} disabled={submitting}>Keep working</Btn><Btn variant="primary" busy={submitting} onClick={() => submit(false)}>Submit now</Btn></div></div></Modal>}
  </div>
}
