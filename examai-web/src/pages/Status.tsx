import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Brand } from '../components/Layout'
import { Alert, Btn } from '../components/ui'
import { api, ApiError } from '../lib/api'

type R = { state: 'checking' | 'ok' | 'degraded' | 'down'; ms?: number; detail?: string }

/** Public page: tells a student (or you) in plain English why the site may be slow or not loading. */
export default function Status() {
  const [r, setR] = useState<R>({ state: 'checking' })
  const check = async () => {
    setR({ state: 'checking' }); const t0 = performance.now()
    try { const h = await api<any>('/health/', { auth: false }); setR({ state: 'ok', ms: Math.round(performance.now() - t0), detail: h?.status }) }
    catch (e) {
      const ms = Math.round(performance.now() - t0)
      if (e instanceof ApiError && e.status === 503) setR({ state: 'degraded', ms })
      else setR({ state: 'down', ms, detail: e instanceof Error ? e.message : '' })
    }
  }
  useEffect(() => { check() }, [])
  return <div className="public"><header className="pub-top"><Brand /><Link to="/" className="btn ghost sm">Home</Link></header>
    <div className="auth-wrap"><div className="auth-card"><h1 style={{ fontSize: '1.6rem' }}>Is EXAMAI working?</h1>
      {r.state === 'checking' && <Alert kind="info">Checking the server… free hosting sleeps when idle and can take about a minute to wake up. Please wait.</Alert>}
      {r.state === 'ok' && <Alert kind="ok">The server is awake and answering ({r.ms} ms). If a page still looks stuck, refresh it.</Alert>}
      {r.state === 'degraded' && <Alert kind="warn">The server is awake but its database is not ready. The site owner should check that the Supabase project is not paused and that the latest update finished deploying.</Alert>}
      {r.state === 'down' && <Alert kind="err">The server did not answer. It may still be waking up (try again in a minute), or the free hosting hours may be used up for this month. {r.detail}</Alert>}
      <div className="row" style={{ marginTop: '.8rem' }}><Btn onClick={check}>Check again</Btn><Link className="btn ghost" to="/login">Go to login</Link></div>
    </div></div></div>
}
