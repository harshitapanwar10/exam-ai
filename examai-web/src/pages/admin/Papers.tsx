import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, Page } from '../../lib/api'
import { errMsg, fmtDay, pick, statusLabel } from '../../lib/util'
import { Alert, Async, Badge, Bar, Btn, Confirm, Modal, PageHeader, Pager, useAsync, useDebounced, useToast } from '../../components/ui'

type AP = { id: string; title: string; uploaded_by: string; status: string; publication_status: string; questions_found: number; page_count: number; progress_percent?: number; created_at: string }
export default function Papers() {
  const toast = useToast(); const [page, setPage] = useState(1); const [q, setQ] = useState(''); const [status, setStatus] = useState(''); const dq = useDebounced(q)
  const st = useAsync(() => api<Page<AP>>('/admin/papers/', { query: { page, page_size: 15, search: dq, status, ordering: '-created_at' } }), [page, dq, status])
  const [view, setView] = useState<AP | null>(null); const [del, setDel] = useState<AP | null>(null); const [rev, setRev] = useState<AP | null>(null)
  return <div className="stack"><PageHeader title="Uploaded papers" sub="Every PDF, who uploaded it and how extraction went." />
    <div className="row"><input className="input grow" style={{ minWidth: 200 }} placeholder="Search title or uploader…" value={q} onChange={e => { setQ(e.target.value); setPage(1) }} aria-label="Search papers" />
      <select className="input" style={{ width: 'auto' }} value={status} onChange={e => { setStatus(e.target.value); setPage(1) }} aria-label="Status filter"><option value="">All statuses</option>{['uploaded', 'queued', 'processing', 'extracted', 'awaiting_verification', 'approved', 'published', 'failed'].map(s => <option key={s} value={s}>{statusLabel(s)}</option>)}</select></div>
    <Async state={st}>{d => <><div className="table-wrap"><table className="t cards"><thead><tr><th>Paper</th><th>Owner</th><th>Extraction</th><th>Questions</th><th>Visibility</th><th>Uploaded</th><th /></tr></thead><tbody>
      {d.results.map(p => <tr key={p.id}><td data-l="Paper"><b>{p.title}</b><div className="tiny muted">{p.page_count} pages</div></td><td data-l="Owner">{p.uploaded_by}</td>
        <td data-l="Extraction"><Badge kind={p.status === 'failed' ? 'bad' : ['awaiting_verification', 'approved', 'published'].includes(p.status) ? 'ok' : 'warn'}>{statusLabel(p.status)}</Badge></td><td data-l="Questions">{p.questions_found}</td>
        <td data-l="Visibility"><Badge kind="gray">{statusLabel(p.publication_status)}</Badge></td><td data-l="Uploaded">{fmtDay(p.created_at)}</td>
        <td><div className="row" style={{ justifyContent: 'flex-end' }}><Btn className="sm" onClick={() => setView(p)}>Questions</Btn>{p.publication_status === 'pending_approval' && <Btn className="sm" variant="primary" onClick={() => setRev(p)}>Review</Btn>}<Btn className="sm" variant="danger" onClick={() => setDel(p)}>Delete</Btn></div></td></tr>)}
      {d.results.length === 0 && <tr><td colSpan={7} className="center muted">No papers.</td></tr>}</tbody></table></div><Pager page={page} count={d.count} size={15} onPage={setPage} /></>}</Async>
    {view && <Questions paper={view} onClose={() => setView(null)} />}
    {del && <Confirm title="Delete this paper?" danger confirmLabel="Delete" onClose={() => setDel(null)} onConfirm={async () => { await api(`/admin/papers/${del.id}/`, { method: 'DELETE' }); toast('Paper deleted', 'ok'); st.reload() }}><p><b>{del.title}</b> by {del.uploaded_by} and all its extracted questions will be removed. This is logged.</p></Confirm>}
    {rev && <Review path={`/admin/papers/${rev.id}/review/`} title={rev.title} onClose={() => { setRev(null); st.reload() }} />}
  </div>
}
export function Review({ path, title, onClose }: { path: string; title: string; onClose: () => void }) {
  const toast = useToast(); const [note, setNote] = useState(''); const [busy, setBusy] = useState(false)
  const go = async (approve: boolean) => { setBusy(true); try { await api(path, { body: { approve, note } }); toast(approve ? 'Approved' : 'Rejected', 'ok'); onClose() } catch (e) { toast(errMsg(e), 'err'); setBusy(false) } }
  return <Modal title={`Review: ${title}`} onClose={onClose}><div className="stack-sm"><textarea className="input" rows={3} placeholder="Note to the owner (required when rejecting)" value={note} onChange={e => setNote(e.target.value)} />
    <div className="row" style={{ justifyContent: 'flex-end' }}><Btn variant="danger" busy={busy} onClick={() => go(false)}>Reject</Btn><Btn variant="primary" busy={busy} onClick={() => go(true)}>Approve</Btn></div></div></Modal>
}
function Questions({ paper, onClose }: { paper: AP; onClose: () => void }) {
  const st = useAsync(() => api<any[]>(`/admin/papers/${paper.id}/questions/`))
  return <Modal title={paper.title} onClose={onClose}><div className="small muted" style={{ marginBottom: '.5rem' }}>Owner: {paper.uploaded_by} · <Link to="/admin/users" onClick={onClose}>users</Link></div>
    <Async state={st}>{q => q.length === 0 ? <Alert kind="warn">No questions were extracted from this paper.</Alert> : <div className="stack-sm">{q.map(x => <div key={x.id} className="q-card"><div className="row spread"><b>Q{x.number ?? '–'}</b><Badge kind="gray">{x.verification_status}</Badge></div>
      <div style={{ whiteSpace: 'pre-wrap' }}>{pick(x)}</div>{x.options.map((o: any) => <div key={o.label} className="small">{o.label}. {pick(o)}</div>)}</div>)}</div>}</Async></Modal>
}
