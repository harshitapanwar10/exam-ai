import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Download } from 'lucide-react'
import { api, download, Page } from '../../lib/api'
import { AdminUser } from '../../lib/types'
import { errMsg, fmtDay } from '../../lib/util'
import { Async, Badge, Btn, PageHeader, Pager, useAsync, useDebounced, useToast } from '../../components/ui'

export const statusBadge = (s: string) => <Badge kind={s === 'active' ? 'ok' : s === 'suspended' ? 'bad' : 'gray'}>{s}</Badge>
export default function Users() {
  const toast = useToast(); const [page, setPage] = useState(1); const [q, setQ] = useState(''); const [role, setRole] = useState(''); const [status, setStatus] = useState(''); const dq = useDebounced(q)
  const query = { search: dq, role, status, ordering: '-date_joined' }
  const st = useAsync(() => api<Page<AdminUser>>('/admin/users/', { query: { ...query, page, page_size: 15 } }), [page, dq, role, status])
  const [busy, setBusy] = useState(false)
  const exp = async () => { setBusy(true); try { await download('/admin/users/export/', 'examai-users.csv', query); toast('CSV downloaded', 'ok') } catch (e) { toast(errMsg(e), 'err') } finally { setBusy(false) } }
  return <div className="stack"><PageHeader title="Users" sub="Search, review and manage every registered account." actions={<Btn busy={busy} onClick={exp}><Download size={16} />Export CSV</Btn>} />
    <div className="row"><input className="input grow" style={{ minWidth: 200 }} placeholder="Search name, username, phone or email…" value={q} onChange={e => { setQ(e.target.value); setPage(1) }} aria-label="Search users" />
      <select className="input" style={{ width: 'auto' }} value={role} onChange={e => { setRole(e.target.value); setPage(1) }} aria-label="Role filter"><option value="">All roles</option>{['student', 'moderator', 'administrator', 'superuser'].map(r => <option key={r}>{r}</option>)}</select>
      <select className="input" style={{ width: 'auto' }} value={status} onChange={e => { setStatus(e.target.value); setPage(1) }} aria-label="Status filter"><option value="">All statuses</option>{['active', 'suspended', 'deactivated'].map(r => <option key={r}>{r}</option>)}</select></div>
    <Async state={st}>{d => <><div className="table-wrap"><table className="t cards"><thead><tr><th>User</th><th>Mobile</th><th>Role</th><th>Status</th><th>Registered</th><th>Last login</th></tr></thead><tbody>
      {d.results.map(u => <tr key={u.id}><td data-l="User"><Link to={`/admin/users/${u.id}`}><b>{u.full_name}</b></Link><div className="tiny muted">@{u.username}</div></td><td data-l="Mobile">{u.phone ?? '—'}</td><td data-l="Role"><Badge kind={u.role === 'student' ? 'gray' : ''}>{u.role}</Badge></td>
        <td data-l="Status">{statusBadge(u.status)}</td><td data-l="Registered">{fmtDay(u.date_joined)}</td><td data-l="Last login">{fmtDay(u.last_login)}</td></tr>)}
      {d.results.length === 0 && <tr><td colSpan={6} className="center muted">No users match.</td></tr>}</tbody></table></div><Pager page={page} count={d.count} size={15} onPage={setPage} /></>}</Async></div>
}
