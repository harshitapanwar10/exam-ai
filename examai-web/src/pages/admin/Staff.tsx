import { useState } from 'react'
import { api, Page } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { AdminUser } from '../../lib/types'
import { errMsg } from '../../lib/util'
import { Alert, Async, Badge, Btn, Field, Modal, PageHeader, useAsync, useDebounced, useToast } from '../../components/ui'

const PERMS: [string, string][] = [['review_papers', 'Review uploaded papers'], ['edit_questions', 'Edit questions'], ['verify_answers', 'Verify answers'], ['review_reports', 'Handle user reports'], ['moderate_tests', 'Approve public tests'],
  ['view_ai_logs', 'View AI logs'], ['manage_taxonomy', 'Manage exams/subjects'], ['manage_users', 'Manage users'], ['view_stats', 'View statistics'], ['manage_leaderboard', 'Manage leaderboard']]

export default function Staff() {
  const { user: me } = useAuth(); const toast = useToast(); const isSuper = me?.role === 'superuser'
  const [sel, setSel] = useState<AdminUser | null>(null); const [add, setAdd] = useState(false)
  const st = useAsync(async () => { const r = await Promise.all(['moderator', 'administrator', 'superuser'].map(role => api<Page<AdminUser>>('/admin/users/', { query: { role, page_size: 100 } }))); return r.flatMap(x => x.results) })
  return <div className="stack"><PageHeader title="Staff & permissions" sub="Moderators only get the permissions you tick. Administrators have full access." actions={<Btn variant="primary" onClick={() => setAdd(true)}>Add staff member</Btn>} />
    {!isSuper && <Alert kind="info">Only a superuser can create administrators or change a superuser's account.</Alert>}
    <Async state={st}>{rows => <div className="table-wrap"><table className="t cards"><thead><tr><th>Name</th><th>Role</th><th>Permissions</th><th /></tr></thead><tbody>
      {rows.map(u => <tr key={u.id}><td data-l="Name"><b>{u.full_name}</b><div className="tiny muted">@{u.username}</div></td><td data-l="Role"><Badge>{u.role}</Badge></td>
        <td data-l="Permissions" className="small">{u.role === 'moderator' ? (u.moderator_permissions.length ? u.moderator_permissions.join(', ') : 'none') : 'All'}</td>
        <td>{u.id !== me?.id && <Btn className="sm" onClick={() => setSel(u)}>Edit</Btn>}</td></tr>)}</tbody></table></div>}</Async>
    {sel && <Edit u={sel} isSuper={isSuper} onClose={() => { setSel(null); st.reload() }} />}
    {add && <AddStaff isSuper={isSuper} onPick={u => { setAdd(false); setSel(u) }} onClose={() => setAdd(false)} />}
    <span hidden>{String(!!toast)}</span></div>
}
function Edit({ u, isSuper, onClose }: { u: AdminUser; isSuper: boolean; onClose: () => void }) {
  const toast = useToast(); const [role, setRole] = useState(u.role); const [perms, setPerms] = useState<string[]>(u.moderator_permissions); const [busy, setBusy] = useState(false); const [err, setErr] = useState('')
  const roles = ['student', 'moderator', ...(isSuper ? ['administrator', 'superuser'] : [])]
  const save = async () => { setBusy(true); setErr(''); try { await api(`/admin/users/${u.id}/state/`, { method: 'PATCH', body: { role, ...(role === 'moderator' ? { moderator_permissions: perms } : {}) } }); toast('Saved', 'ok'); onClose() } catch (e) { setErr(errMsg(e)); setBusy(false) } }
  return <Modal title={`${u.full_name} (@${u.username})`} onClose={onClose}><div className="stack-sm">
    <label className="field"><span>Role</span><select className="input" value={role} onChange={e => setRole(e.target.value as any)}>{roles.map(r => <option key={r}>{r}</option>)}</select></label>
    {role === 'moderator' && <div className="stack-sm"><b className="small">Permissions</b>{PERMS.map(([k, l]) => <label key={k} className="row"><input type="checkbox" checked={perms.includes(k)} onChange={e => setPerms(e.target.checked ? [...perms, k] : perms.filter(x => x !== k))} />{l}</label>)}</div>}
    {role === 'student' && <Alert kind="warn">Setting the role to student removes all staff access.</Alert>}
    {err && <Alert kind="err">{err}</Alert>}<div className="row" style={{ justifyContent: 'flex-end' }}><Btn onClick={onClose}>Cancel</Btn><Btn variant="primary" busy={busy} onClick={save}>Save</Btn></div></div></Modal>
}
function AddStaff({ onPick, onClose }: { isSuper: boolean; onPick: (u: AdminUser) => void; onClose: () => void }) {
  const [q, setQ] = useState(''); const dq = useDebounced(q)
  const st = useAsync(() => dq.length >= 2 ? api<Page<AdminUser>>('/admin/users/', { query: { search: dq, role: 'student', page_size: 8 } }) : Promise.resolve(null), [dq])
  return <Modal title="Add staff member" onClose={onClose}><div className="stack-sm"><p className="small muted">Staff are existing registered users. Search for the person, then choose their role.</p>
    <Field label="Search name, username or mobile" value={q} onChange={e => setQ(e.target.value)} autoFocus />
    {st.data && (st.data.results.length === 0 ? <div className="small muted">No matching students.</div> : st.data.results.map(u => <button key={u.id} className="btn block" style={{ justifyContent: 'space-between' }} onClick={() => onPick(u)}><span>{u.full_name} <span className="muted">@{u.username}</span></span><span>Select</span></button>))}</div></Modal>
}
