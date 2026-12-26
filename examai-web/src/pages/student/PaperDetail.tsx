import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { BookmarkPlus, Play, RefreshCw, Trash2, KeyRound } from 'lucide-react'
import { api, Page } from '../../lib/api'
import { Paper, Question, Test } from '../../lib/types'
import { errMsg, fmtDate, pick, statusLabel } from '../../lib/util'
import { Alert, Async, Badge, Bar, Btn, Confirm, Field, Modal, PageHeader, Pager, useAsync, useToast } from '../../components/ui'
import { paperKind } from './Papers'
import { GenerateBar, useAnswerStatus } from './answerKeyShared'

const READY = ['awaiting_verification', 'approved', 'published']
const ANSWER_LABEL: Record<string, [string, 'ok' | 'warn' | 'gray' | 'bad']> = {
  officially_verified: ['Officially verified', 'ok'], source_supported: ['Verified with sources', 'ok'], ai_suggested: ['AI suggestion – unverified', 'warn'],
  needs_manual_verification: ['Needs manual review', 'gray'], disputed: ['Disputed', 'bad'], corrected: ['Corrected', 'ok'],
  conflicting_sources: ['Conflicting sources', 'bad'], unreadable_question: ['Unreadable question', 'gray'] }

export default function PaperDetail() {
  const { id } = useParams(); const nav = useNavigate(); const toast = useToast()
  const st = useAsync(() => api<Paper>(`/papers/${id}/`), [id])
  const p = st.data
  // poll while the backend is extracting (OCR runs in the background)
  useEffect(() => {
    if (!p || READY.includes(p.status) || p.status === 'failed') return
    const t = setInterval(async () => { try { st.setData(await api<Paper>(`/papers/${id}/`)) } catch { /* retry */ } }, 2000)
    return () => clearInterval(t)
  }, [p?.status, id]) // eslint-disable-line
  const [qpage, setQpage] = useState(1)
  const qs = useAsync(() => p && READY.includes(p.status) ? api<Page<Question>>(`/papers/${id}/questions/`, { query: { page: qpage, page_size: 20, ordering: 'question_number' } }) : Promise.resolve(null), [id, qpage, p?.status])
  const [dlg, setDlg] = useState<'' | 'test' | 'key' | 'delete'>('')
  const ak = useAnswerStatus(p && READY.includes(p.status) ? id : undefined, () => qs.reload())

  const reprocess = async () => { try { st.setData(await api<Paper>(`/papers/${id}/reprocess/`, { body: { force: true } })); toast('Processing restarted', 'ok') } catch (e) { toast(errMsg(e), 'err') } }
  const save = async (q: Question) => { try { await api('/questions/saved/', { body: { question: q.id } }); toast('Saved to your notebook', 'ok') } catch (e) { toast(errMsg(e), 'err') } }

  return <Async state={st}>{p => <div className="stack">
    <PageHeader title={p.title} sub={<>{fmtDate(p.created_at)} · {p.file_format.toUpperCase()} · {p.original_filename}</>}
      actions={<>{READY.includes(p.status) && <Btn variant="primary" onClick={() => setDlg('test')}><Play size={16} />Create test &amp; start</Btn>}
        <Btn variant="danger" className="sm" onClick={() => setDlg('delete')} aria-label="Delete paper"><Trash2 size={16} /></Btn></>} />
    <div className="card stack-sm">
      <div className="row spread"><b>Status</b><Badge kind={paperKind(p.status)}>{statusLabel(p.status)}</Badge></div>
      {!READY.includes(p.status) && p.status !== 'failed' && <><Bar value={p.progress_percent} /><div className="small muted">{p.current_step || 'Queued…'} ({p.progress_percent}%) — this page updates automatically.</div></>}
      {p.status === 'failed' && <><Alert kind="err">{p.error_message || 'Extraction failed.'}</Alert><div><Btn onClick={reprocess}><RefreshCw size={16} />Try again</Btn></div></>}
      {READY.includes(p.status) && <div className="row small"><span><b>{p.questions_found}</b> questions found</span>{p.questions_flagged > 0 && <span style={{ color: 'var(--warn)' }}>· {p.questions_flagged} flagged for checking</span>}<span className="muted">· {p.page_count} pages · {p.extraction_method || 'text'} extraction</span></div>}
      {Array.isArray(p.warnings) && p.warnings.length > 0 && <Alert kind="warn"><b>Extraction notes</b><ul style={{ margin: '.3rem 0 0', paddingLeft: '1.1rem' }}>{p.warnings.slice(0, 6).map((w: any, i: number) => <li key={i}>{typeof w === 'string' ? w : w.message ?? JSON.stringify(w)}</li>)}</ul></Alert>}
    </div>
    {READY.includes(p.status) && <GenerateBar paperId={p.id} st={ak.st} active={ak.active} reload={() => { ak.reload(); qs.reload() }} showLink />}
    {READY.includes(p.status) && <>
      <div className="row spread"><h2>Extracted questions</h2><span className="row" style={{ gap: '.4rem' }}><Link className="btn sm" to={`/app/papers/${p.id}/omr`}><KeyRound size={15} />OMR answer sheet</Link><Btn className="sm" onClick={() => setDlg('key')}>Paste answer key text</Btn></span></div>
      <Async state={qs}>{d => !d ? null : d.results.length === 0 ? <div className="card muted">No questions were extracted. Try re-uploading a clearer file.</div> : <>
        <div className="stack-sm">{d.results.map(q => <div key={q.id} className="q-card">
          <div className="row spread"><b>Q{q.question_number ?? '–'}</b><div className="pill-row">
            {q.answer ? <Badge kind={(ANSWER_LABEL[q.answer.verification_status] ?? ['', ''])[1] as any}>{(ANSWER_LABEL[q.answer.verification_status] ?? [q.answer.verification_status])[0]}</Badge> : <Badge kind="gray">No answer yet</Badge>}
            {q.is_incomplete && <Badge kind="warn">Incomplete</Badge>}{q.is_duplicate && <Badge kind="gray">Duplicate</Badge>}
            <button className="btn ghost sm" aria-label="Save question" onClick={() => save(q)}><BookmarkPlus size={16} /></button></div></div>
          <div className="qtext" style={{ fontSize: '1rem', margin: '.4rem 0' }}>{pick(q)}</div>
          <div className="stack-sm">{q.options.map(o => <div key={o.label} className="small" style={{ fontWeight: q.answer?.correct_option === o.label ? 700 : 400, color: q.answer?.correct_option === o.label ? 'var(--ok)' : undefined }}>
            {o.label}. {pick(o)}{q.answer?.correct_option === o.label ? ' ✓' : ''}</div>)}</div></div>)}</div>
        <Pager page={qpage} count={d.count} size={20} onPage={setQpage} /></>}</Async></>}
    {dlg === 'test' && <CreateTest paper={p} answered={ak.st?.summary.with_answer ?? null} aiReady={!!ak.st?.ai.configured} generating={ak.active} onClose={() => setDlg('')} />}
    {dlg === 'key' && <AnswerKey paper={p} onClose={() => { setDlg(''); qs.reload() }} />}
    {dlg === 'delete' && <Confirm title="Delete this paper?" danger confirmLabel="Delete" onClose={() => setDlg('')} onConfirm={async () => { await api(`/papers/${p.id}/`, { method: 'DELETE' }); toast('Paper deleted', 'ok'); nav('/app/papers') }}>
      <p>This removes the paper, its extracted questions and the uploaded files. Tests built from it must be deleted first.</p></Confirm>}
  </div>}</Async>
}

function CreateTest({ paper, answered, aiReady, generating, onClose }: { paper: Paper; answered: number | null; aiReady: boolean; generating: boolean; onClose: () => void }) {
  const nav = useNavigate(); const [f, setF] = useState({ title: paper.title, duration_minutes: '60', marks: '1', neg: '0.333333', language: 'both' })
  const [busy, setBusy] = useState(false); const [err, setErr] = useState('')
  const go = async (start: boolean) => {
    setBusy(true); setErr('')
    try {
      const t = await api<Test>('/tests/from-paper/', { body: { paper: paper.id, title: f.title, duration_minutes: Number(f.duration_minutes), marks_per_question: f.marks, negative_marks_per_question: f.neg, language: f.language } })
      await api(`/tests/${t.id}/publish/`, { method: 'POST' })
      if (!start) return nav(`/app/tests/${t.id}`)
      const a = await api<{ id: string }>('/attempts/start/', { body: { test: t.id } }); nav(`/app/exam/${a.id}`)
    } catch (e) { setErr(errMsg(e)); setBusy(false) }
  }
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value })
  return <Modal title="Create a test from this paper" onClose={onClose}><div className="stack-sm">
    <Field label="Test title" value={f.title} onChange={set('title')} />
    <div className="grid g2"><Field label="Duration (minutes)" type="number" min={1} max={600} value={f.duration_minutes} onChange={set('duration_minutes')} />
      <label className="field"><span>Language</span><select className="input" value={f.language} onChange={set('language')}><option value="en">English</option><option value="hi">Hindi</option><option value="both">Bilingual</option></select></label>
      <Field label="Marks per question" type="number" step="0.25" min={0} value={f.marks} onChange={set('marks')} />
      <label className="field"><span>Negative marking (per wrong answer)</span><select className="input" value={['0.333333', '0.25', '0.5', '0', '1'].includes(f.neg) ? f.neg : 'custom'} onChange={e => e.target.value !== 'custom' && setF({ ...f, neg: e.target.value })}>
        <option value="0.333333">1/3 mark (standard)</option><option value="0.25">1/4 mark</option><option value="0.5">1/2 mark</option><option value="1">1 mark</option><option value="0">No negative marking</option>{!['0.333333', '0.25', '0.5', '0', '1'].includes(f.neg) && <option value="custom">Custom ({f.neg})</option>}</select></label></div>
    {answered === 0 && <Alert kind="warn">{generating ? 'The AI is still generating the answer key. Wait for it to finish, or the test will have nothing to score.' : aiReady ? 'This paper has no answers yet. Close this window and press “Generate Answer Key with AI” first.' : 'This paper has no answers and AI is not set up. Enter the answers by hand first, or the test will have nothing to score.'}</Alert>}
    <Alert kind="info">The test is private to you. Questions without a trusted answer are not scored unless unverified answers are allowed (default for private tests).</Alert>
    {err && <Alert kind="err">{err}</Alert>}
    <div className="row" style={{ justifyContent: 'flex-end' }}><Btn busy={busy} onClick={() => go(false)}>Create test</Btn><Btn variant="primary" busy={busy} onClick={() => go(true)}><Play size={16} />Create &amp; start now</Btn></div></div></Modal>
}

function AnswerKey({ paper, onClose }: { paper: Paper; onClose: () => void }) {
  const toast = useToast(); const [text, setText] = useState(''); const [busy, setBusy] = useState(false); const [err, setErr] = useState('')
  const go = async () => {
    setBusy(true); setErr('')
    try { const r = await api<{ applied: any[]; ignored?: any[] }>(`/papers/${paper.id}/answer-key/`, { body: { text } }); toast(`Applied ${r.applied.length} answers`, 'ok'); onClose() }
    catch (e) { setErr(errMsg(e)) } finally { setBusy(false) }
  }
  return <Modal title="Enter answer key" onClose={onClose}><div className="stack-sm">
    <p className="small muted">Type the key from your own source, e.g. <code>1-A 2-C 3-B</code> or one per line. These answers are marked as supplied by you; they are not marked "officially verified".</p>
    <textarea className="input" rows={5} value={text} onChange={e => setText(e.target.value)} placeholder="1-A 2-C 3-B 4-D" />
    {err && <Alert kind="err">{err}</Alert>}<div className="row" style={{ justifyContent: 'flex-end' }}><Btn onClick={onClose}>Cancel</Btn><Btn variant="primary" busy={busy} disabled={!text.trim()} onClick={go}>Apply key</Btn></div></div></Modal>
}
