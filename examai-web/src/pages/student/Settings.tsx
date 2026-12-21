import { FormEvent, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Laptop, LogOut, Smartphone } from 'lucide-react'
import { api, ApiError } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { Examination, Session, User } from '../../lib/types'
import { errMsg, fmtDate, fmtDay } from '../../lib/util'
import { Alert, Async, Badge, Btn, Confirm, Field, PageHeader, useAsync, useToast } from '../../components/ui'
import { DeliveryNote } from '../Auth'
import { Page } from '../../lib/api'

export default function Settings() {
  const { user, setUser, logoutAll, logout } = useAuth(); const toast = useToast(); const nav = useNavigate()
  const u = user!
  const [name, setName] = useState(u.full_name); const [prof, setProf] = useState(u.profile); const [busy, setBusy] = useState(false)
  const exams = useAsync(() => api<Page<Examination>>('/examinations/', { query: { page_size: 100 } }))
  const sessions = useAsync(() => api<Session[]>('/auth/sessions/'))
  const [dlg, setDlg] = useState<'' | 'all' | 'deactivate'>('')

  const saveProfile = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true)
    try { const r = await api<User>('/users/me/', { method: 'PATCH', body: { full_name: name, profile: { bio: prof.bio, preferred_language: prof.preferred_language, preparation_status: prof.preparation_status, show_on_leaderboard: prof.show_on_leaderboard, display_name: prof.display_name, target_examinations: prof.target_examinations } } }); setUser(r); toast('Profile saved', 'ok') }
    catch (x) { toast(errMsg(x), 'err') } finally { setBusy(false) }
  }
  return <div className="stack" style={{ maxWidth: 820 }}>
    <PageHeader title="Account settings" sub={<>@{u.username} · member since {fmtDay(u.created_at)}</>} />
    <form className="card stack-sm" onSubmit={saveProfile}><h2>Profile</h2>
      <Field label="Full name" value={name} onChange={e => setName(e.target.value)} required />
      <Field label="Public display name (leaderboard)" value={prof.display_name} onChange={e => setProf({ ...prof, display_name: e.target.value })} hint="Leave empty to use your full name." maxLength={60} />
      <label className="field"><span>About you</span><textarea className="input" rows={2} maxLength={300} value={prof.bio} onChange={e => setProf({ ...prof, bio: e.target.value })} /></label>
      <div className="grid g2"><label className="field"><span>Preferred language</span><select className="input" value={prof.preferred_language} onChange={e => setProf({ ...prof, preferred_language: e.target.value as any })}><option value="en">English</option><option value="hi">Hindi</option></select></label>
        <label className="field"><span>Preparation level</span><select className="input" value={prof.preparation_status} onChange={e => setProf({ ...prof, preparation_status: e.target.value })}>{['beginner', 'intermediate', 'advanced', 'exam_ready'].map(x => <option key={x} value={x}>{x.replace('_', ' ')}</option>)}</select></label></div>
      <label className="field"><span>Target examinations</span><select multiple className="input" style={{ minHeight: 110 }} value={prof.target_examinations} onChange={e => setProf({ ...prof, target_examinations: Array.from(e.target.selectedOptions).map(o => o.value) })}>{exams.data?.results.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
      <label className="row"><input type="checkbox" checked={prof.show_on_leaderboard} onChange={e => setProf({ ...prof, show_on_leaderboard: e.target.checked })} /> Show me on public leaderboards</label>
      <div><Btn variant="primary" busy={busy} type="submit">Save profile</Btn></div></form>

    <PhoneCard />
    <PasswordCard />

    <div className="card stack-sm"><div className="row spread"><h2>Active sessions</h2><Btn className="sm" onClick={() => setDlg('all')}><LogOut size={15} />Log out of all devices</Btn></div>
      <Async state={sessions}>{s => <div className="stack-sm">{s.map(x => <div key={x.id} className="row spread card flat" style={{ padding: '.6rem .8rem' }}>
        <div className="row grow">{/Mobile|Android|iPhone/i.test(x.user_agent) ? <Smartphone size={20} /> : <Laptop size={20} />}<div><div className="small" style={{ wordBreak: 'break-all' }}>{x.user_agent.slice(0, 70) || 'Unknown device'}</div><div className="tiny muted">{x.ip_address} · last active {fmtDate(x.last_used_at)}</div></div></div>
        {x.current ? <Badge kind="ok">This device</Badge> : <Btn className="sm" onClick={async () => { try { await api(`/auth/sessions/${x.id}/`, { method: 'DELETE' }); toast('Session ended', 'ok'); sessions.reload() } catch (e) { toast(errMsg(e), 'err') } }}>End</Btn>}</div>)}</div>}</Async></div>

    <div className="card stack-sm"><h2>Session</h2><div className="row"><Btn onClick={async () => { await logout(); nav('/login') }}><LogOut size={16} />Log out</Btn><Btn variant="danger" onClick={() => setDlg('deactivate')}>Deactivate account</Btn></div></div>
    {dlg === 'all' && <Confirm title="Log out everywhere?" confirmLabel="Log out all devices" onClose={() => setDlg('')} onConfirm={async () => { await logoutAll(); nav('/login') }}><p>Every device, including this one, will need to log in again.</p></Confirm>}
    {dlg === 'deactivate' && <DeactivateDialog onClose={() => setDlg('')} />}
  </div>
}

function PasswordCard() {
  const toast = useToast(); const nav = useNavigate(); const { logout } = useAuth()
  const [f, setF] = useState({ old: '', next: '', again: '' }); const [err, setErr] = useState(''); const [busy, setBusy] = useState(false)
  const go = async (e: FormEvent) => {
    e.preventDefault(); setErr(''); if (f.next !== f.again) return setErr('New passwords do not match.')
    setBusy(true)
    try { await api('/auth/password/change/', { body: { old_password: f.old, new_password: f.next } }); toast('Password changed. Please log in again.', 'ok'); await logout(); nav('/login') }
    catch (x) { setErr(x instanceof ApiError ? Object.values(x.fieldErrors())[0] || x.message : errMsg(x)) } finally { setBusy(false) }
  }
  return <form className="card stack-sm" onSubmit={go}><h2>Change password</h2>
    <Field label="Current password" type="password" value={f.old} onChange={e => setF({ ...f, old: e.target.value })} autoComplete="current-password" required />
    <div className="grid g2"><Field label="New password" type="password" value={f.next} onChange={e => setF({ ...f, next: e.target.value })} autoComplete="new-password" hint="Minimum 8 characters." required />
      <Field label="Confirm new password" type="password" value={f.again} onChange={e => setF({ ...f, again: e.target.value })} autoComplete="new-password" required /></div>
    {err && <Alert kind="err">{err}</Alert>}<div><Btn busy={busy} type="submit">Change password</Btn></div></form>
}

function PhoneCard() {
  const { user, setUser } = useAuth(); const toast = useToast()
  const [open, setOpen] = useState(false); const [phone, setPhone] = useState(''); const [code, setCode] = useState(''); const [sent, setSent] = useState<any>(null); const [err, setErr] = useState(''); const [busy, setBusy] = useState(false)
  const send = async (e: FormEvent) => { e.preventDefault(); setBusy(true); setErr(''); try { setSent(await api('/users/me/phone/send-otp/', { body: { phone } })) } catch (x) { setErr(errMsg(x)) } finally { setBusy(false) } }
  const confirm = async (e: FormEvent) => { e.preventDefault(); setBusy(true); setErr(''); try { setUser(await api<User>('/users/me/phone/confirm/', { body: { phone, code } })); toast('Mobile number updated', 'ok'); setOpen(false); setSent(null); setCode('') } catch (x) { setErr(errMsg(x)) } finally { setBusy(false) } }
  return <div className="card stack-sm"><div className="row spread"><h2>Mobile number</h2>{!open && <Btn className="sm" onClick={() => setOpen(true)}>Change</Btn>}</div>
    <div>{user?.phone ?? 'Not set'} {user?.phone_verified && <Badge kind="ok">Verified</Badge>}</div>
    {open && !sent && <form className="stack-sm" onSubmit={send}><Field label="New mobile number" type="tel" value={phone} onChange={e => setPhone(e.target.value)} required />{err && <Alert kind="err">{err}</Alert>}<div className="row"><Btn busy={busy} variant="primary" type="submit">Send code</Btn><Btn onClick={() => setOpen(false)}>Cancel</Btn></div></form>}
    {open && sent && <form className="stack-sm" onSubmit={confirm}><DeliveryNote sent={sent} /><Field label="Verification code" inputMode="numeric" value={code} onChange={e => setCode(e.target.value.replace(/\D/g, ''))} required />{err && <Alert kind="err">{err}</Alert>}<div className="row"><Btn busy={busy} variant="primary" type="submit">Verify & update</Btn><Btn onClick={() => { setOpen(false); setSent(null) }}>Cancel</Btn></div></form>}</div>
}

function DeactivateDialog({ onClose }: { onClose: () => void }) {
  const { logout } = useAuth(); const nav = useNavigate(); const [pw, setPw] = useState('')
  return <Confirm title="Deactivate your account?" danger confirmLabel="Deactivate" onClose={onClose} onConfirm={async () => { await api('/users/me/deactivate/', { body: { password: pw } }); await logout(); nav('/') }}>
    <p>You will be logged out everywhere and will not be able to log in again. Contact support to reactivate.</p>
    <Field label="Confirm with your password" type="password" value={pw} onChange={e => setPw(e.target.value)} /></Confirm>
}
