import { api } from '../../lib/api'
import { Alert, Async, Badge, Btn, PageHeader, useAsync } from '../../components/ui'

type Sys = {
  database: { ok: boolean; latency_ms?: number; error?: string }; pending_migrations: string[]
  version: { commit?: string; python: string; django: string }; debug: boolean
  free_only_mode: boolean; free_only_locked_by_server: boolean; otp_provider: string; storage_backend: string; background_jobs: string
  frontend_url?: string; cors_origins?: string[]; optional_services: Record<string, any>
  counts: { users_by_role: Record<string, number>; papers: number; tests: number; attempts: number }
}
const Row = ({ k, children }: { k: string; children: any }) => <tr><td className="muted" style={{ width: '40%' }}>{k}</td><td>{children}</td></tr>

export default function System() {
  const st = useAsync(() => api<Sys>('/admin/system/'))
  return <div className="stack"><PageHeader title="System health" sub="Live status of the server, database and free-only rules. No passwords or keys are ever shown here." actions={<Btn onClick={st.reload}>Refresh</Btn>} />
    <Async state={st}>{d => <>
      {!d.database.ok && <Alert kind="err">The database is not reachable: {d.database.error}. If you use Supabase free, check the project is not paused.</Alert>}
      {d.pending_migrations.length > 0 && <Alert kind="warn">{d.pending_migrations.length} database update(s) not applied yet. Redeploy the backend.</Alert>}
      <div className="card"><table className="t"><tbody>
        <Row k="Database"><Badge kind={d.database.ok ? 'ok' : 'warn'}>{d.database.ok ? 'connected' : 'problem'}</Badge> {d.database.latency_ms != null && <span className="small muted">{d.database.latency_ms} ms</span>}</Row>
        <Row k="Free-only mode (students pay ₹0)"><Badge kind={d.free_only_mode ? 'ok' : 'warn'}>{d.free_only_mode ? 'ON' : 'OFF'}</Badge> {d.free_only_locked_by_server && <span className="small muted">locked by server setting</span>}</Row>
        <Row k="OTP provider">{d.otp_provider}</Row>
        <Row k="File storage">{d.storage_backend}</Row>
        <Row k="Background jobs">{d.background_jobs}</Row>
        <Row k="Debug mode"><Badge kind={d.debug ? 'warn' : 'ok'}>{d.debug ? 'ON (should be off)' : 'off'}</Badge></Row>
        <Row k="Version">commit {d.version.commit?.slice(0, 7) || 'unknown'} · Python {d.version.python} · Django {d.version.django}</Row>
        {Object.entries(d.optional_services).map(([k, v]) => <Row key={k} k={`Service: ${k}`}>{typeof v === 'boolean' ? (v ? 'configured' : 'not set') : String(v)}</Row>)}
      </tbody></table></div>
      <div className="card"><h3>Data</h3><div className="pill-row">
        {Object.entries(d.counts.users_by_role).map(([r, n]) => <Badge key={r} kind="gray">{r}: {n}</Badge>)}
        <Badge kind="gray">papers: {d.counts.papers}</Badge><Badge kind="gray">tests: {d.counts.tests}</Badge><Badge kind="gray">attempts: {d.counts.attempts}</Badge></div></div>
    </>}</Async></div>
}
