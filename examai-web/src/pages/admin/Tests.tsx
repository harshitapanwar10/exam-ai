import { useState } from 'react'
import { api, Page } from '../../lib/api'
import { fmtDay, statusLabel } from '../../lib/util'
import { Async, Badge, Btn, PageHeader, Pager, useAsync, useDebounced } from '../../components/ui'
import { Review } from './Papers'

type AT = { id: string; title: string; created_by: string; visibility: string; publication_status: string; question_count: number; moderation_note: string; created_at: string }
export default function Tests() {
  const [page, setPage] = useState(1); const [q, setQ] = useState(''); const [status, setStatus] = useState(''); const dq = useDebounced(q); const [rev, setRev] = useState<AT | null>(null)
  const st = useAsync(() => api<Page<AT>>('/admin/tests/', { query: { page, page_size: 15, search: dq, publication_status: status, ordering: '-created_at' } }), [page, dq, status])
  return <div className="stack"><PageHeader title="Test series" sub="All tests; approve public tests that contain unverified answers." />
    <div className="row"><input className="input grow" style={{ minWidth: 200 }} placeholder="Search tests…" value={q} onChange={e => { setQ(e.target.value); setPage(1) }} aria-label="Search tests" />
      <select className="input" style={{ width: 'auto' }} value={status} onChange={e => { setStatus(e.target.value); setPage(1) }} aria-label="Status filter"><option value="">All statuses</option>{['draft', 'pending_approval', 'published', 'rejected', 'archived'].map(s => <option key={s} value={s}>{statusLabel(s)}</option>)}</select></div>
    <Async state={st}>{d => <><div className="table-wrap"><table className="t cards"><thead><tr><th>Test</th><th>Creator</th><th>Questions</th><th>Visibility</th><th>Status</th><th>Created</th><th /></tr></thead><tbody>
      {d.results.map(t => <tr key={t.id}><td data-l="Test"><b>{t.title}</b>{t.moderation_note && <div className="tiny muted">Note: {t.moderation_note}</div>}</td><td data-l="Creator">{t.created_by}</td><td data-l="Questions">{t.question_count}</td><td data-l="Visibility"><Badge kind="gray">{t.visibility}</Badge></td>
        <td data-l="Status"><Badge kind={t.publication_status === 'published' ? 'ok' : t.publication_status === 'pending_approval' ? 'warn' : t.publication_status === 'rejected' ? 'bad' : 'gray'}>{statusLabel(t.publication_status)}</Badge></td><td data-l="Created">{fmtDay(t.created_at)}</td>
        <td>{t.publication_status === 'pending_approval' && <Btn className="sm" variant="primary" onClick={() => setRev(t)}>Review</Btn>}</td></tr>)}
      {d.results.length === 0 && <tr><td colSpan={7} className="center muted">No tests.</td></tr>}</tbody></table></div><Pager page={page} count={d.count} size={15} onPage={setPage} /></>}</Async>
    {rev && <Review path={`/admin/tests/${rev.id}/review/`} title={rev.title} onClose={() => { setRev(null); st.reload() }} />}</div>
}
