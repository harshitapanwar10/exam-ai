import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, RefreshCw, Sparkles, Pencil } from 'lucide-react'
import { api, Page } from '../../lib/api'
import { Paper, Question } from '../../lib/types'
import { errMsg, pick } from '../../lib/util'
import { Alert, Async, Badge, Btn, Modal, PageHeader, Pager, useAsync, useToast } from '../../components/ui'
import { GenerateBar, aiErrorHelp, getMode, useAnswerStatus } from './answerKeyShared'

const LABEL: Record<string, [string, 'ok' | 'warn' | 'gray' | 'bad']> = {
  officially_verified: ['Officially verified', 'ok'], source_supported: ['Verified with reliable sources', 'ok'], calculated: ['Verified by calculation', 'ok'],
  corrected: ['Corrected by you', 'ok'], ai_suggested: ['UNVERIFIED – AI suggestion only', 'warn'], ai_agreement: ['AI agreement – not independently verified', 'warn'],
  ai_disagreement: ['AI disagreement – manual review required', 'bad'], needs_manual_verification: ['Insufficient evidence', 'gray'], disputed: ['Disputed', 'bad'],
  conflicting_sources: ['Conflicting sources', 'bad'], unreadable_question: ['Unreadable question', 'gray'], generation_failed: ['Generation failed', 'bad'] }

function confidence(s: number | null | undefined): [string, 'ok' | 'warn' | 'gray'] | null {
  if (s === null || s === undefined) return null
  const v = s <= 1 ? s * 100 : s
  return v >= 80 ? [`High confidence (${Math.round(v)}%)`, 'ok'] : v >= 55 ? [`Medium confidence (${Math.round(v)}%)`, 'warn'] : [`Low confidence (${Math.round(v)}%)`, 'gray']
}

const PRIO: Record<number, string> = { 1: 'Priority 1 · Official answer key', 2: 'Priority 2 · Government publication', 3: 'Priority 3 · NCERT', 4: 'Priority 4 · Reference book / previous-year paper', 5: 'Priority 5 · Trusted source' }

export default function AnswerKeyPage() {
  const { id } = useParams(); const toast = useToast()
  const [page, setPage] = useState(1); const [sel, setSel] = useState<string[]>([]); const [edit, setEdit] = useState<Question | null>(null); const [busy, setBusy] = useState('')
  const paper = useAsync(() => api<Paper>(`/papers/${id}/`), [id])
  const qs = useAsync(() => api<Page<Question>>(`/papers/${id}/questions/`, { query: { page, page_size: 20, ordering: 'question_number' } }), [id, page])
  const ak = useAnswerStatus(id, () => qs.reload())
  const run = async (key: string, body: Record<string, unknown>, ok: string) => {
    setBusy(key)
    try { await api(`/ai/papers/${id}/generate-answers/`, { body: { ...body, ...(getMode() ? { mode: getMode() } : {}) } }); toast(ok, 'ok'); setSel([]); await ak.reload() }
    catch (e: any) { toast(aiErrorHelp(e?.code, errMsg(e)), 'err') } finally { setBusy('') }
  }
  const off = (!ak.st?.ai.configured && !ak.st?.ai.library_ready) || ak.active
  const toggle = (qid: string) => setSel(s => s.includes(qid) ? s.filter(x => x !== qid) : [...s, qid])
  return <div className="stack">
    <PageHeader title="Answer key" sub={<Async state={paper}>{p => <>{p.title}</>}</Async>} actions={<Link className="btn" to={`/app/papers/${id}`}><ArrowLeft size={16} />Back to paper</Link>} />
    {id && <GenerateBar paperId={id} st={ak.st} active={ak.active} reload={() => { ak.reload(); qs.reload() }} />}
    <div className="card row" style={{ flexWrap: 'wrap' }}>
      <Btn busy={busy === 'sel'} disabled={off || sel.length === 0} onClick={() => run('sel', { question_ids: sel }, `Generating answers for ${sel.length} question(s)…`)}><Sparkles size={16} />Generate for selected ({sel.length})</Btn>
      <Btn busy={busy === 'retry'} disabled={off} onClick={() => run('retry', { only_missing: true }, 'Retrying the missing answers…')}><RefreshCw size={16} />Retry missing / failed</Btn>
      <Btn busy={busy === 'unc'} disabled={off} onClick={() => run('unc', { only_uncertain: true }, 'Regenerating the uncertain answers…')}>Regenerate uncertain</Btn>
      <Btn busy={busy === 'all'} disabled={off} onClick={() => confirm('Generate again for the whole paper? Answers you corrected by hand are kept.') && run('all', { force: true }, 'Regenerating the whole answer key…')}>Generate for entire paper</Btn>
    </div>
    <Async state={qs} empty={d => d.results.length === 0}>{d => <><div className="stack">{d.results.map(q => {
      const a = q.answer, lab = a ? LABEL[a.verification_status] : null, conf = a?.correct_option ? confidence(a?.ai_confidence_score) : null, refs = q.references ?? []
      return <div key={q.id} className="q-card card">
        <div className="row spread"><label className="row" style={{ gap: '.5rem' }}><input type="checkbox" checked={sel.includes(q.id)} onChange={() => toggle(q.id)} aria-label={`Select question ${q.question_number}`} /><b>Q{q.question_number ?? '–'}</b></label>
          <div className="pill-row">{a?.correct_option ? <Badge kind="ok">Answer: {a.correct_option}</Badge> : a ? <Badge kind="warn">No answer chosen</Badge> : <Badge kind="gray">Not generated yet</Badge>}
            {lab && <Badge kind={lab[1]}>{lab[0]}</Badge>}{conf && <Badge kind={conf[1]}>{conf[0]}</Badge>}
            <button className="btn ghost sm" aria-label="Correct answer" onClick={() => setEdit(q)}><Pencil size={15} /></button></div></div>
        <div className="qtext" style={{ fontSize: '1rem', margin: '.4rem 0' }}>{pick(q)}</div>
        <div className="stack-sm">{q.options.map(o => <div key={o.label} className="small" style={{ fontWeight: a?.correct_option === o.label ? 700 : 400, color: a?.correct_option === o.label ? 'var(--ok)' : undefined }}>{o.label}. {pick(o)}{a?.correct_option === o.label ? ' ✓' : ''}</div>)}</div>
        {(a?.short_explanation || a?.explanation) && <div className="small" style={{ marginTop: '.5rem' }}><b>Why:</b> {a.short_explanation || a.explanation}</div>}
        <Decision q={q} />
        {refs.length > 0 ? <div className="small" style={{ marginTop: '.3rem' }}><b>Sources:</b> {refs.map(r => <div key={r.id} style={{ marginTop: '.2rem' }}>
            {r.document_title
              ? <><b>{r.document_title}</b>{r.chapter && <> · {r.chapter}</>}{r.page_number ? <> · page {r.page_number}</> : null} <Badge kind={r.is_official ? 'ok' : 'gray'}>{PRIO[r.priority ?? 0] ?? 'Reference library'}</Badge>
                {r.source_url && <> · <a href={r.source_url} target="_blank" rel="noopener noreferrer">open source</a></>}</>
              : <><a href={r.source_url} target="_blank" rel="noopener noreferrer">{r.source_title || r.source_domain}</a>{r.is_official && ' (official)'}</>}
            {r.supporting_text && <div className="muted" style={{ fontStyle: 'italic' }}>“{r.supporting_text}”</div>}</div>)}</div>
          : a?.correct_option && <div className="small muted" style={{ marginTop: '.3rem' }}>No source found — UNVERIFIED. This is the AI's own reasoning, please double-check.</div>}
      </div>})}</div><Pager page={page} count={d.count} size={20} onPage={setPage} /></>}</Async>
    {edit && <Correct q={edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); qs.reload(); ak.reload() }} />}
  </div>
}

function Correct({ q, onClose, onSaved }: { q: Question; onClose: () => void; onSaved: () => void }) {
  const toast = useToast(); const [opt, setOpt] = useState(q.answer?.correct_option ?? ''); const [why, setWhy] = useState(q.answer?.short_explanation || q.answer?.explanation || ''); const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    try { await api(`/questions/${q.id}/answer/`, { method: 'PUT', body: { correct_option: opt, reason: 'Corrected on the answer-key page', explanation: why } }); toast('Answer saved', 'ok'); onSaved() }
    catch (e) { toast(errMsg(e), 'err') } finally { setBusy(false) }
  }
  return <Modal title={`Correct answer – Q${q.question_number ?? ''}`} onClose={onClose}><div className="stack-sm">
    <div className="row" style={{ flexWrap: 'wrap' }}>{q.options.map(o => <label key={o.label} className="row" style={{ gap: '.3rem' }}><input type="radio" name="opt" checked={opt === o.label} onChange={() => setOpt(o.label)} />{o.label}</label>)}</div>
    <textarea className="input" rows={3} value={why} onChange={e => setWhy(e.target.value)} placeholder="Short explanation (optional)" />
    <Alert kind="info">Your correction replaces the AI answer and is protected from being overwritten.</Alert>
    <div className="row" style={{ justifyContent: 'flex-end' }}><Btn onClick={onClose}>Cancel</Btn><Btn variant="primary" busy={busy} disabled={!opt} onClick={save}>Save answer</Btn></div></div></Modal>
}

const PNAME: Record<string, string> = { gemini: 'Gemini', openai: 'ChatGPT', anthropic: 'Claude' }

/** AI agreement + expandable "AI comparison" / "Other options" panels (only when the decision engine recorded them). */
function Decision({ q }: { q: Question }) {
  const d = q.answer?.decision, votes = Object.entries(d?.providers ?? {}), others = Object.entries(d?.other_options ?? {})
  if (!d || (votes.length < 2 && others.length === 0 && !d.math && !d.date_check)) return null
  return <div className="small" style={{ marginTop: '.4rem' }}>
    {votes.length > 1 && <div className="row" style={{ gap: '.4rem', flexWrap: 'wrap' }}><b>AI agreement:</b>
      {votes.map(([n, v]) => <Badge key={n} kind={v.answer ? (d.agreement === 'agree' ? 'ok' : 'warn') : 'gray'}>{PNAME[n] ?? n}: {v.answer ?? 'not sure'}</Badge>)}</div>}
    {votes.length > 1 && d.agreement === 'agree' && !(q.references ?? []).length && <div className="muted">The AIs agree with each other, but that is not proof: no source page confirms it yet.</div>}
    {d.math && <div className={d.math.source === 'question' ? '' : 'muted'}><b>Calculation:</b> {d.math.expression} = {d.math.value}{d.math.option ? ` → option ${d.math.option}` : ' (no option matches)'} <span className="muted">({d.math.source === 'question' ? 'worked out by EXAMAI from the question text, independent of the AI' : 'expression written by the AI, only used as a consistency check'})</span></div>}
    {d.date_check && <div className={d.date_check.ok ? '' : 'muted'}><b>Current-affairs date check:</b> {d.date_check.note}</div>}
    {votes.length > 1 && <details><summary>AI comparison</summary><div className="stack-sm" style={{ marginTop: '.3rem' }}>
      {votes.map(([n, v]) => <div key={n}><b>{PNAME[n] ?? n}</b> {v.model && <span className="muted">({v.model})</span>} → {v.answer ?? 'not sure'}{v.confidence != null && <> · confidence {Math.round((v.confidence <= 1 ? v.confidence * 100 : v.confidence))}%</>}{v.explanation && <div className="muted">{v.explanation}</div>}</div>)}
      {d.judge?.provider && <div><b>Re-check by {PNAME[d.judge.provider] ?? d.judge.provider}:</b> {d.judge.answer ?? 'no answer'}</div>}
      {(d.notes ?? []).map((n, i) => <div key={i} className="muted">{n}</div>)}</div></details>}
    {others.length > 0 && <details><summary>Other options analysis</summary><div className="stack-sm" style={{ marginTop: '.3rem' }}>
      {others.map(([l, t]) => <div key={l}><b>{l}.</b> {t}</div>)}</div></details>}
  </div>
}
