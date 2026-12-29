import { FormEvent, useEffect, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { Brand } from '../components/Layout'
import { Alert, Btn, Field, Tabs } from '../components/ui'
import { api, ApiError } from '../lib/api'
import { useAuth } from '../lib/auth'
import { errMsg } from '../lib/util'

const Shell = ({ title, sub, children }: { title: string; sub?: string; children: any }) => (
  <div className="public"><header className="pub-top"><Brand /><Link to="/" className="btn ghost sm">Home</Link></header>
    <div className="auth-wrap"><div className="auth-card"><h1 style={{ fontSize: '1.6rem' }}>{title}</h1>{sub && <p className="muted">{sub}</p>}{children}</div></div></div>)

export function Login() {
  const { login } = useAuth(); const nav = useNavigate(); const loc = useLocation() as any
  const [identifier, setI] = useState(''); const [password, setP] = useState(''); const [err, setErr] = useState(''); const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr('')
    try { await login(identifier.trim(), password); nav(loc.state?.from ?? '/app', { replace: true }) } catch (x) { setErr(errMsg(x)) } finally { setBusy(false) }
  }
  return <Shell title="Welcome back" sub="Log in with your username and password. No OTP needed.">
    <form className="stack-sm" onSubmit={submit}>
      <Field label="Username" value={identifier} onChange={e => setI(e.target.value)} autoComplete="username" autoCapitalize="none" required autoFocus />
      <Field label="Password" type="password" value={password} onChange={e => setP(e.target.value)} autoComplete="current-password" required />
      {err && <Alert kind="err">{err}</Alert>}
      <Btn variant="primary" className="block" busy={busy} type="submit">Log in</Btn>
      <div className="row spread small"><Link to="/forgot-password">Forgot password?</Link><Link to="/register">Create account</Link></div>
    </form></Shell>
}

/** Separate administrator sign-in. Student accounts are refused by the server (no tokens issued). */
export function AdminLogin() {
  const { login, user, isStaff, logout } = useAuth(); const nav = useNavigate()
  const [identifier, setI] = useState(''); const [password, setP] = useState(''); const [err, setErr] = useState(''); const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr('')
    try { await login(identifier.trim(), password, true); nav('/admin', { replace: true }) } catch (x) { setErr(errMsg(x)) } finally { setBusy(false) }
  }
  if (user && isStaff) return <Navigate to="/admin" replace />
  if (user) return <Shell title="Administrator sign-in" sub="">
    <Alert kind="warn">You are signed in as a student (<b>{user.username}</b>). Students cannot open the Admin Panel.</Alert>
    <div className="row" style={{ marginTop: '.8rem' }}><Btn onClick={() => logout()}>Log out and sign in as administrator</Btn><Link className="btn ghost" to="/app">Back to student app</Link></div></Shell>
  return <Shell title="Administrator sign-in" sub="For EXAMAI staff only. Students: use the normal login page.">
    <form className="stack-sm" onSubmit={submit}>
      <Field label="Admin username" value={identifier} onChange={e => setI(e.target.value)} autoComplete="username" autoCapitalize="none" required autoFocus />
      <Field label="Password" type="password" value={password} onChange={e => setP(e.target.value)} autoComplete="current-password" required />
      {err && <Alert kind="err">{err}</Alert>}
      <Btn variant="primary" className="block" busy={busy} type="submit">Open Admin Panel</Btn>
      <div className="small"><Link to="/login">Student login</Link></div>
    </form></Shell>
}

type Sent = { resend_after_seconds: number; expires_in_seconds: number; delivery: 'sms' | 'demo' | 'development'; dev_code?: string; demo_code?: string | null }

/** Shared "enter mobile -> receive code" UI note: honest about development mode. */
export function DeliveryNote({ sent }: { sent: Sent | null }) {
  if (!sent) return null
  if (sent.delivery === 'sms') return <Alert kind="ok">A code was sent by SMS. It expires in {Math.round(sent.expires_in_seconds / 60)} minutes.</Alert>
  if (sent.delivery === 'demo') return <Alert kind="warn"><b>DEMO MODE — no SMS was sent.</b> This free demo does not verify that the number is yours.{sent.demo_code && <> Your code is <b className="mono">{sent.demo_code}</b>. It expires in {Math.round(sent.expires_in_seconds / 60)} minutes.</>}</Alert>
  return <Alert kind="warn"><b>Development mode — no SMS was sent.</b> The server is not connected to an SMS provider.{sent.dev_code && <> Your code is <b className="mono">{sent.dev_code}</b>.</>}</Alert>
}

function useCountdown(start: number) {
  const [n, setN] = useState(0)
  useEffect(() => { setN(start) }, [start])
  useEffect(() => { if (n <= 0) return; const t = setTimeout(() => setN(n - 1), 1000); return () => clearTimeout(t) }, [n])
  return n
}

export function Register() {
  const { completeRegistration } = useAuth(); const nav = useNavigate()
  const [step, setStep] = useState(1)
  const [phone, setPhone] = useState(''); const [sent, setSent] = useState<Sent | null>(null); const [code, setCode] = useState(''); const [token, setToken] = useState('')
  const [f, setF] = useState({ full_name: '', username: '', email: '', password: '', confirm_password: '' })
  const [err, setErr] = useState(''); const [fe, setFe] = useState<Record<string, string>>({}); const [busy, setBusy] = useState(false)
  const wait = useCountdown(sent?.resend_after_seconds ?? 0)
  const [demo, setDemo] = useState(false); const [closed, setClosed] = useState(false)
  useEffect(() => { api<any>('/site/', { auth: false }).then(d => setClosed(d?.registration_open === false)).catch(() => {}) }, [])
  useEffect(() => { api<any>('/health/', { auth: false }).then(h => setDemo(h?.optional_services?.sms_otp === 'demo_mode_no_sms')).catch(() => {}) }, [])

  const send = async (e?: FormEvent) => {
    e?.preventDefault(); setBusy(true); setErr('')
    try { const d = await api<Sent>('/auth/register/otp/send/', { body: { phone }, auth: false }); setSent({ ...d }); setStep(2); setCode('') }
    catch (x) { setErr(errMsg(x)); if (x instanceof ApiError && x.code === 'phone_already_registered') setErr('This number is already registered. Please log in instead.') } finally { setBusy(false) }
  }
  const verify = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr('')
    try { const d = await api<{ verification_token: string }>('/auth/register/otp/verify/', { body: { phone, code }, auth: false }); setToken(d.verification_token); setStep(3) }
    catch (x) { setErr(errMsg(x)) } finally { setBusy(false) }
  }
  const finish = async (e: FormEvent) => {
    e.preventDefault(); setErr(''); setFe({})
    if (f.password.length < 8) return setFe({ password: 'Use at least 8 characters.' })
    if (f.password !== f.confirm_password) return setFe({ confirm_password: 'Passwords do not match.' })
    setBusy(true)
    try { await completeRegistration({ ...f, email: f.email.trim() || undefined, verification_token: token }); nav('/app', { replace: true }) }
    catch (x) {
      if (x instanceof ApiError) { setFe(x.fieldErrors()); if (x.code === 'otp_invalid') { setErr('Your phone verification expired. Please verify your number again.'); setStep(1) } else setErr(x.status === 400 ? '' : x.message) } else setErr(errMsg(x))
    } finally { setBusy(false) }
  }
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value })
  return <Shell title="Create your account" sub={step === 1 ? 'First, verify your mobile number.' : step === 2 ? `Enter the code sent to ${phone}` : 'Almost done — choose your username and password.'}>
    {closed && <Alert kind="warn">New registrations are paused right now. Existing students can still <Link to="/login">log in</Link>.</Alert>}
    <div className="steps"><i className="on" /><i className={step > 1 ? 'on' : ''} /><i className={step > 2 ? 'on' : ''} /></div>
    {step === 1 && <form className="stack-sm" onSubmit={send}>
      {demo && <Alert kind="warn"><b>DEMO MODE.</b> No SMS will be sent; the code appears on the next screen.</Alert>}
      <Field label="Mobile number" type="tel" inputMode="tel" placeholder="98765 43210" value={phone} onChange={e => setPhone(e.target.value)} hint="10-digit Indian mobile, or +country code for others." required autoFocus />
      {err && <Alert kind="err">{err}</Alert>}
      <Btn variant="primary" className="block" busy={busy} type="submit">Send verification code</Btn>
      <div className="small center">Already registered? <Link to="/login">Log in</Link></div></form>}
    {step === 2 && <form className="stack-sm" onSubmit={verify}>
      <DeliveryNote sent={sent} />
      <Field label="Verification code" className="otp-box" inputMode="numeric" autoComplete="one-time-code" maxLength={8} value={code} onChange={e => setCode(e.target.value.replace(/\D/g, ''))} required autoFocus />
      {err && <Alert kind="err">{err}</Alert>}
      <Btn variant="primary" className="block" busy={busy} type="submit" disabled={code.length < 4}>Verify</Btn>
      <div className="row spread small"><button type="button" className="btn ghost sm" onClick={() => { setStep(1); setErr('') }}>Change number</button>
        <button type="button" className="btn ghost sm" disabled={wait > 0 || busy} onClick={() => send()}>{wait > 0 ? `Resend in ${wait}s` : 'Resend code'}</button></div></form>}
    {step === 3 && <form className="stack-sm" onSubmit={finish}>
      <Field label="Full name" value={f.full_name} onChange={set('full_name')} error={fe.full_name} autoComplete="name" required />
      <Field label="Username" value={f.username} onChange={set('username')} error={fe.username} autoCapitalize="none" autoComplete="username" hint="3–30 letters, digits, _ or ." required />
      <Field label="Email (optional)" type="email" value={f.email} onChange={set('email')} error={fe.email} autoComplete="email" />
      <Field label="Password" type="password" value={f.password} onChange={set('password')} error={fe.password} autoComplete="new-password" hint="Minimum 8 characters." required />
      <Field label="Confirm password" type="password" value={f.confirm_password} onChange={set('confirm_password')} error={fe.confirm_password} autoComplete="new-password" required />
      {err && <Alert kind="err">{err}</Alert>}
      <Btn variant="primary" className="block" busy={busy} type="submit">Create account</Btn></form>}
  </Shell>
}

export function Forgot() {
  const nav = useNavigate()
  const [mode, setMode] = useState<'phone' | 'email'>('phone')
  const [phone, setPhone] = useState(''); const [email, setEmail] = useState(''); const [code, setCode] = useState(''); const [pw, setPw] = useState(''); const [pw2, setPw2] = useState('')
  const [stage, setStage] = useState<'ask' | 'reset' | 'emailed' | 'done'>('ask'); const [err, setErr] = useState(''); const [busy, setBusy] = useState(false)
  const ask = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr('')
    try { await api('/auth/password/forgot/', { body: mode === 'phone' ? { phone } : { email }, auth: false }); setStage(mode === 'phone' ? 'reset' : 'emailed') }
    catch (x) { setErr(errMsg(x)) } finally { setBusy(false) }
  }
  const reset = async (e: FormEvent) => {
    e.preventDefault(); setErr('')
    if (pw !== pw2) return setErr('Passwords do not match.')
    setBusy(true)
    try { await api('/auth/password/reset/', { body: { phone, code, new_password: pw }, auth: false }); setStage('done') }
    catch (x) { setErr(x instanceof ApiError && x.fieldErrors().new_password || errMsg(x)) } finally { setBusy(false) }
  }
  return <Shell title="Reset your password">
    {stage === 'ask' && <form className="stack-sm" onSubmit={ask}>
      <Tabs value={mode} onChange={setMode} items={[{ id: 'phone', label: 'By SMS code' }, { id: 'email', label: 'By email link' }]} />
      {mode === 'phone' ? <Field label="Registered mobile number" type="tel" value={phone} onChange={e => setPhone(e.target.value)} required />
        : <Field label="Email address" type="email" value={email} onChange={e => setEmail(e.target.value)} required />}
      {err && <Alert kind="err">{err}</Alert>}
      <Btn variant="primary" className="block" busy={busy} type="submit">Continue</Btn><Link to="/login" className="small center" style={{ display: 'block' }}>Back to login</Link></form>}
    {stage === 'reset' && <form className="stack-sm" onSubmit={reset}>
      <Alert kind="info">If this number is registered, a code has been sent. In development mode the code is printed in the backend console instead of being sent by SMS.</Alert>
      <Field label="Code" inputMode="numeric" value={code} onChange={e => setCode(e.target.value.replace(/\D/g, ''))} required />
      <Field label="New password" type="password" value={pw} onChange={e => setPw(e.target.value)} hint="Minimum 8 characters." required />
      <Field label="Confirm new password" type="password" value={pw2} onChange={e => setPw2(e.target.value)} required />
      {err && <Alert kind="err">{err}</Alert>}<Btn variant="primary" className="block" busy={busy} type="submit">Set new password</Btn></form>}
    {stage === 'emailed' && <div className="stack-sm"><Alert kind="ok">If that email is registered, a reset link has been sent.</Alert><Link className="btn block" to="/login">Back to login</Link></div>}
    {stage === 'done' && <div className="stack-sm"><Alert kind="ok">Password changed. All your devices were signed out.</Alert><Btn variant="primary" className="block" onClick={() => nav('/login')}>Log in</Btn></div>}
  </Shell>
}
