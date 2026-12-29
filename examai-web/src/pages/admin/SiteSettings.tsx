import { useEffect, useState } from 'react'
import { api } from '../../lib/api'
import { errMsg } from '../../lib/util'
import { Alert, Async, Btn, PageHeader, useAsync, useToast } from '../../components/ui'

type S = { registration_open: boolean; announcement: string; updated_at?: string }

export default function SiteSettings() {
  const toast = useToast(); const st = useAsync(() => api<S>('/admin/site-settings/'))
  const [open, setOpen] = useState(true); const [note, setNote] = useState(''); const [busy, setBusy] = useState(false); const [err, setErr] = useState('')
  useEffect(() => { if (st.data) { setOpen(st.data.registration_open); setNote(st.data.announcement) } }, [st.data])
  const save = async () => {
    setBusy(true); setErr('')
    try { await api('/admin/site-settings/', { method: 'PATCH', body: { registration_open: open, announcement: note } }); toast('Settings saved', 'ok'); st.reload() } catch (e) { setErr(errMsg(e)) } finally { setBusy(false) }
  }
  return <div className="stack"><PageHeader title="Website settings" sub="Small switches for the whole site. Every change is written to the activity log." />
    <Async state={st}>{() => <div className="card stack-sm">
      <label className="row" style={{ gap: '.6rem' }}><input type="checkbox" checked={open} onChange={e => setOpen(e.target.checked)} /><span><b>Allow new student registrations</b><div className="small muted">Turn off to pause sign-ups. Existing students can still log in.</div></span></label>
      <label className="field"><span>Announcement shown to students (max 300 characters, leave empty for none)</span>
        <textarea className="input" rows={3} maxLength={300} value={note} onChange={e => setNote(e.target.value)} /></label>
      {err && <Alert kind="err">{err}</Alert>}
      <div><Btn variant="primary" busy={busy} onClick={save}>Save settings</Btn></div>
      <div className="small muted">Free-only mode is not changed here. It is locked by the server setting FREE_ONLY_MODE.</div>
    </div>}</Async></div>
}
