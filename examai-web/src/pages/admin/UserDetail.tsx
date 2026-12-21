import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { AdminUser } from '../../lib/types'
import { errMsg, fmtDate, fmtDay, pct } from '../../lib/util'
import { Alert, Async, Badge, Btn, Confirm, PageHeader, useAsync, useToast } from '../../components/ui'
import { statusBadge } from './Users'

export default function UserDetail() {
  const { id } = useParams(); const nav = useNavigate(); const toast = useToast(); const { user: me } = useAuth()
  const st = useAsync(() => api<any>(`/admin/users/${id}/overview/`), [id])
  const [dlg, setDlg] = useState<'' | 'delete' | 'suspend'>(''); const [busy, setBusy] = useState(false)
  const full = me?.role === 'administrator' || me?.role === 'superuser'
  const setState = async (status: string) => { setBusy(true); try { await api(`/admin/users/${id}/state/`, { method: 'PATCH', body: { status } }); toast(`Account ${status}`, 'ok'); st.reload() } catch (e) { toast(errMsg(e), 'err') } finally { setBusy(false) } }
  return <Async state={st}>{d => { const u: AdminUser = d.user; const self = me?.id === u.id; return <div className="stack">
    <PageHeader title={u.full_name} sub={<>@{u.username} · {statusBadge(u.status)} · <Badge>{u.role}</Badge></>} actions={<Link to="/admin/users" className="btn">← All users</Link>} />
    <div className="grid g2">
      <div className="card"><h2>Profile</h2><dl className="kv"><dt>Mobile</dt><dd>{u.phone ?? '—'} {u.phone_verified && <Badge kind="ok">verified</Badge>}</dd><dt>Email</dt><dd>{u.email ?? '—'}</dd><dt>Registered</dt><dd>{fmtDate(u.date_joined)}</dd><dt>Last login</dt><dd>{fmtDate(u.last_login)}</dd><dt>User ID</dt><dd className="tiny mono">{u.id}</dd></dl></div>
      <div className="card"><h2>Activity</h2><div className="grid g3" style={{ gap: '.6rem' }}>{Object.entries(d.counts as Record<string, number>).map(([k, v]) => <div key={k} className="card flat center" style={{ padding: '.6rem' }}><b style={{ fontSize: '1.3rem' }}>{v}</b><div className="tiny muted">{k.replace('_', ' ')}</div></div>)}</div></div></div>
    <div className="card stack-sm"><h2>Account control</h2>
      {self ? <Alert kind="info">This is your own account — you cannot change its status or delete it here.</Alert> : <div className="row">
        {u.status !== 'active' && <Btn variant="primary" busy={busy} onClick={() => setState('active')}>Activate</Btn>}
        {u.status === 'active' && <><Btn busy={busy} onClick={() => setState('deactivated')}>Deactivate</Btn><Btn busy={busy} onClick={() => setDlg('suspend')}>Suspend</Btn></>}
        {full && <Btn variant="danger" onClick={() => setDlg('delete')}>Delete account…</Btn>}</div>}
      <div className="small muted">Suspending or deactivating signs the user out of every device immediately.</div></div>
    <div className="card"><h2>Uploaded papers</h2>{d.papers.length === 0 ? <div className="muted small">No uploads.</div> : <div className="table-wrap"><table className="t cards"><thead><tr><th>Title</th><th>Status</th><th>Questions</th><th>Uploaded</th></tr></thead><tbody>{d.papers.map((p: any) => <tr key={p.id}><td data-l="Title">{p.title}</td><td data-l="Status"><Badge>{p.status}</Badge></td><td data-l="Questions">{p.questions_found}</td><td data-l="Uploaded">{fmtDay(p.created_at)}</td></tr>)}</tbody></table></div>}</div>
    <div className="card"><h2>Test results</h2>{d.results.length === 0 ? <div className="muted small">No completed tests.</div> : <div className="table-wrap"><table className="t cards"><thead><tr><th>Test</th><th>Score</th><th>%</th><th>Date</th></tr></thead><tbody>{d.results.map((r: any) => <tr key={r.id}><td data-l="Test">{r.test__title}</td><td data-l="Score">{r.score} / {r.max_score}</td><td data-l="%">{pct(r.percentage)}</td><td data-l="Date">{fmtDay(r.created_at)}</td></tr>)}</tbody></table></div>}</div>
    <div className="card"><h2>Recent logins</h2>{d.recent_logins.length === 0 ? <div className="muted small">None recorded.</div> : <div className="stack-sm">{d.recent_logins.map((l: any, i: number) => <div key={i} className="row spread small"><span><Badge kind={l.success ? 'ok' : 'bad'}>{l.success ? 'success' : 'failed'}</Badge> {l.ip_address}</span><span className="muted">{fmtDate(l.created_at)}</span></div>)}</div>}</div>
    {dlg === 'suspend' && <Confirm title="Suspend this account?" confirmLabel="Suspend" danger onClose={() => setDlg('')} onConfirm={() => setState('suspended')}><p>{u.full_name} will be signed out everywhere and cannot log in until you activate the account again.</p></Confirm>}
    {dlg === 'delete' && <Confirm title="Delete account permanently?" danger confirmLabel="Delete permanently" typed={u.username} onClose={() => setDlg('')} onConfirm={async v => { await api(`/admin/users/${u.id}/`, { method: 'DELETE', body: { confirm_username: v } }); toast('Account deleted', 'ok'); nav('/admin/users') }}>
      <p>This permanently deletes the account and its uploaded papers, attempts and results. It cannot be undone. If their tests are used by others, deletion is refused — deactivate instead.</p></Confirm>}
  </div> }}</Async>
}
