import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Play, Star, Trash2, Globe, Lock } from 'lucide-react'
import { api, Page } from '../../lib/api'
import { Result, Test } from '../../lib/types'
import { errMsg, fmtDate, pct, statusLabel, fmtMarks } from '../../lib/util'
import { Alert, Async, Badge, Btn, Confirm, PageHeader, useAsync, useToast } from '../../components/ui'
import { testKind } from './Tests'

export default function TestDetail() {
  const { id } = useParams(); const nav = useNavigate(); const toast = useToast()
  const st = useAsync(() => api<Test>(`/tests/${id}/`), [id])
  const res = useAsync(() => api<Page<Result>>('/results/', { query: { test: id, page_size: 20 } }), [id])
  const [busy, setBusy] = useState(''); const [del, setDel] = useState(false)
  const act = async (name: string, fn: () => Promise<any>, ok?: string) => { setBusy(name); try { await fn(); if (ok) toast(ok, 'ok'); st.reload() } catch (e) { toast(errMsg(e), 'err') } finally { setBusy('') } }
  const start = async () => { setBusy('start'); try { const a = await api<{ id: string }>('/attempts/start/', { body: { test: id } }); nav(`/app/exam/${a.id}`) } catch (e) { toast(errMsg(e), 'err'); setBusy('') } }

  return <Async state={st}>{t => <div className="stack">
    <PageHeader title={t.title} sub={t.description || undefined} actions={<>
      <Btn className="sm" onClick={() => act('bm', () => api(`/tests/${t.id}/bookmark/`, { method: t.is_bookmarked ? 'DELETE' : 'POST' }))} aria-label="Bookmark"><Star size={16} fill={t.is_bookmarked ? '#f59e0b' : 'none'} /></Btn>
      {t.is_owner && <Btn className="sm" variant="danger" onClick={() => setDel(true)} aria-label="Delete test"><Trash2 size={16} /></Btn>}</>} />
    <div className="grid g4">{[['Questions', t.question_count], ['Duration', `${t.duration_minutes} min`], ['Total marks', t.total_marks], ['Negative marking', `−${fmtMarks(t.negative_marks_per_question)} each`]].map(([k, v]) =>
      <div key={k as string} className="card"><div className="small muted">{k}</div><b style={{ fontSize: '1.3rem', fontFamily: 'var(--display)' }}>{v}</b></div>)}</div>
    <div className="card stack-sm">
      <div className="pill-row"><Badge kind={testKind(t.publication_status)}>{statusLabel(t.publication_status)}</Badge><Badge kind="gray">{t.visibility === 'public' ? <><Globe size={12} /> Public</> : <><Lock size={12} /> Private</>}</Badge><Badge kind="gray">Answers: {statusLabel(t.answer_release_policy)}</Badge></div>
      {t.moderation_note && <Alert kind="warn">Moderator note: {t.moderation_note}</Alert>}
      {t.publication_status === 'pending_approval' && <Alert kind="info">Waiting for a moderator to approve this public test.</Alert>}
      {t.publication_status === 'published' ? <div><Btn variant="primary" busy={busy === 'start'} onClick={start}><Play size={16} />{(res.data?.count ?? 0) > 0 ? 'Start another attempt' : 'Start test'}</Btn></div>
        : t.is_owner && t.publication_status === 'draft' && <div className="row"><Btn variant="primary" busy={busy === 'pub'} onClick={() => act('pub', () => api(`/tests/${t.id}/publish/`, { method: 'POST' }), 'Test published')}>Publish test</Btn>
          <span className="small muted">Publishing makes it startable (private tests stay visible only to you).</span></div>}
      {t.is_owner && t.publication_status === 'published' && <div className="row">
        {t.attempt_count === 0 && <Btn className="sm" busy={busy === 'vis'} onClick={() => act('vis', async () => { await api(`/tests/${t.id}/unpublish/`, { method: 'POST' }); await api(`/tests/${t.id}/`, { method: 'PATCH', body: { visibility: t.visibility === 'public' ? 'private' : 'public' } }); await api(`/tests/${t.id}/publish/`, { method: 'POST' }) }, 'Visibility updated')}>Make {t.visibility === 'public' ? 'private' : 'public'}</Btn>}
        {t.answer_release_policy === 'manual' && !t.answers_released_at && <Btn className="sm" onClick={() => act('rel', () => api(`/tests/${t.id}/release-answers/`, { method: 'POST' }), 'Answers released')}>Release answers</Btn>}</div>}
    </div>
    <div className="card"><h2>Your attempts</h2>
      <Async state={res}>{r => r.results.length === 0 ? <div className="muted small">You haven't attempted this test yet.</div> :
        <div className="stack-sm">{r.results.map(x => <Link key={x.id} to={`/app/results/${x.attempt}`} className="row spread" style={{ color: 'inherit' }}>
          <span>Attempt {x.attempt_number} · <span className="muted small">{fmtDate(x.submitted_at)}</span></span><span><b>{x.score}</b>/{x.max_score} <Badge kind={Number(x.percentage) >= 40 ? 'ok' : 'warn'}>{pct(x.percentage)}</Badge></span></Link>)}</div>}</Async></div>
    {del && <Confirm title="Delete this test?" danger confirmLabel="Delete" onClose={() => setDel(false)} onConfirm={async () => { await api(`/tests/${t.id}/`, { method: 'DELETE' }); toast('Test deleted', 'ok'); nav('/app/tests') }}>
      <p>Tests that people have already attempted cannot be deleted — unpublish them instead.</p></Confirm>}
  </div>}</Async>
}
