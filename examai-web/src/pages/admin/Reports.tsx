import { useState } from 'react'
import { api, Page } from '../../lib/api'
import { errMsg, fmtDate, statusLabel } from '../../lib/util'
import { Async, Badge, Btn, Modal, PageHeader, Pager, useAsync, useToast } from '../../components/ui'

export default function Reports() {
  const toast = useToast(); const [page, setPage] = useState(1); const [status, setStatus] = useState('open'); const [sel, setSel] = useState<any>(null); const [note, setNote] = useState('')
  const st = useAsync(() => api<Page<any>>('/admin/reports/', { query: { page, page_size: 15, status } }), [page, status])
  const handle = async (s: string) => { try { await api(`/admin/reports/${sel.id}/handle/`, { body: { status: s, note } }); toast('Report updated', 'ok'); setSel(null); setNote(''); st.reload() } catch (e) { toast(errMsg(e), 'err') } }
  return <div className="stack"><PageHeader title="User reports" sub="Problems students flagged in questions, answers and tests." />
    <select className="input" style={{ width: 'auto' }} value={status} onChange={e => { setStatus(e.target.value); setPage(1) }} aria-label="Status filter">{['', 'open', 'reviewing', 'resolved', 'dismissed'].map(s => <option key={s} value={s}>{s ? statusLabel(s) : 'All'}</option>)}</select>
    <Async state={st}>{d => <><div className="stack-sm">{d.results.map(r => <div key={r.id} className="card"><div className="row spread"><div className="pill-row"><Badge>{r.target_type}</Badge><Badge kind="gray">{statusLabel(r.reason)}</Badge><Badge kind={r.status === 'open' ? 'warn' : 'ok'}>{r.status}</Badge></div><span className="tiny muted">{fmtDate(r.created_at)} · by {r.reporter}</span></div>
      {r.details && <p className="small" style={{ margin: '.5rem 0 0' }}>{r.details}</p>}{r.resolution_note && <p className="tiny muted">Resolution: {r.resolution_note}</p>}
      <div style={{ marginTop: '.5rem' }}><Btn className="sm" onClick={() => setSel(r)}>Handle</Btn></div></div>)}
      {d.results.length === 0 && <div className="card empty">No reports.</div>}</div><Pager page={page} count={d.count} size={15} onPage={setPage} /></>}</Async>
    {sel && <Modal title="Handle report" onClose={() => setSel(null)}><div className="stack-sm"><textarea className="input" rows={3} placeholder="Resolution note" value={note} onChange={e => setNote(e.target.value)} /><div className="row" style={{ justifyContent: 'flex-end' }}>
      <Btn onClick={() => handle('reviewing')}>Mark reviewing</Btn><Btn onClick={() => handle('dismissed')}>Dismiss</Btn><Btn variant="primary" onClick={() => handle('resolved')}>Resolve</Btn></div></div></Modal>}</div>
}
