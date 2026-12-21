import { useState } from 'react'
import { api, Page } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { fmtDate } from '../../lib/util'
import { Async, Badge, Loading, PageHeader, Pager, Tabs, useAsync, useDebounced } from '../../components/ui'

export default function Activity() {
  const { user } = useAuth(); const full = user?.role === 'administrator' || user?.role === 'superuser'
  const [tab, setTab] = useState<'login' | 'admin' | 'ai'>('login'); const [page, setPage] = useState(1); const [onlyFailed, setOnlyFailed] = useState(false); const [q, setQ] = useState(''); const dq = useDebounced(q)
  const path = tab === 'login' ? '/admin/login-history/' : tab === 'admin' ? '/admin/activity-logs/' : '/admin/ai-logs/'
  const st = useAsync(() => api<Page<any> & { forTab?: string }>(path, { query: { page, page_size: 20, ...(tab === 'login' ? { search: dq, success: onlyFailed ? 'false' : '' } : {}) } }).then(d => ({ ...d, forTab: tab })), [tab, page, onlyFailed, dq])
  return <div className="stack"><PageHeader title="Activity logs" sub="Logins, administrator actions and AI usage." />
    <Tabs value={tab} onChange={t => { setTab(t); setPage(1) }} items={[{ id: 'login', label: 'Login history' }, ...(full ? [{ id: 'admin' as const, label: 'Admin actions' }] : []), { id: 'ai', label: 'AI & errors' }]} />
    {tab === 'login' && <div className="row"><input className="input grow" placeholder="Search username or IP…" value={q} onChange={e => { setQ(e.target.value); setPage(1) }} aria-label="Search logins" /><label className="row"><input type="checkbox" checked={onlyFailed} onChange={e => { setOnlyFailed(e.target.checked); setPage(1) }} />Failed only</label></div>}
    <Async state={st}>{d => d.forTab !== tab ? <Loading /> : <><div className="table-wrap"><table className="t cards">
      {tab === 'login' && <><thead><tr><th>When</th><th>Account</th><th>Result</th><th>IP</th><th>Device</th></tr></thead><tbody>{d.results.map(r => <tr key={r.id}><td data-l="When">{fmtDate(r.created_at)}</td><td data-l="Account">{r.username ? '@' + r.username : r.identifier}</td><td data-l="Result"><Badge kind={r.success ? 'ok' : 'bad'}>{r.success ? 'success' : r.reason || 'failed'}</Badge></td><td data-l="IP">{r.ip_address}</td><td data-l="Device" className="tiny">{(r.user_agent || '').slice(0, 50)}</td></tr>)}</tbody></>}
      {tab === 'admin' && <><thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Target</th><th>Details</th></tr></thead><tbody>{d.results.map(r => <tr key={r.id}><td data-l="When">{fmtDate(r.created_at)}</td><td data-l="Actor">{r.actor}</td><td data-l="Action"><Badge>{r.action}</Badge></td><td data-l="Target">{r.target_type} {String(r.target_id).slice(0, 8)}</td><td data-l="Details" className="tiny">{JSON.stringify(r.details ?? {}).slice(0, 80)}</td></tr>)}</tbody></>}
      {tab === 'ai' && <><thead><tr><th>When</th><th>User</th><th>Feature</th><th>Status</th><th>Provider</th><th>Error</th></tr></thead><tbody>{d.results.map(r => <tr key={r.id}><td data-l="When">{fmtDate(r.created_at)}</td><td data-l="User">{r.user}</td><td data-l="Feature">{r.feature}</td><td data-l="Status"><Badge kind={r.status === 'success' ? 'ok' : 'bad'}>{r.status}</Badge></td><td data-l="Provider">{r.provider}</td><td data-l="Error" className="tiny">{r.error}</td></tr>)}</tbody></>}
    </table>{d.results.length === 0 && <div className="empty small">Nothing recorded yet.</div>}</div><Pager page={page} count={d.count} size={20} onPage={setPage} /></>}</Async></div>
}
