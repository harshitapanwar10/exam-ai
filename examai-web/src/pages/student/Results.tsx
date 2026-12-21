import { useState } from 'react'
import { Link } from 'react-router-dom'
import { History } from 'lucide-react'
import { api, Page } from '../../lib/api'
import { Result } from '../../lib/types'
import { fmtDate, fmtDuration, pct } from '../../lib/util'
import { Async, Badge, Empty, PageHeader, Pager, useAsync } from '../../components/ui'

export default function Results() {
  const [page, setPage] = useState(1)
  const st = useAsync(() => api<Page<Result>>('/results/', { query: { page, page_size: 10, ordering: '-created_at' } }), [page])
  return <div className="stack"><PageHeader title="My results" sub="Your complete test history." />
    <Async state={st}>{d => d.results.length === 0 ? <div className="card"><Empty icon={<History size={40} />} title="No results yet">Finish a test and it will appear here.</Empty></div> : <>
      <div className="stack-sm">{d.results.map(r => <Link key={r.id} to={`/app/results/${r.attempt}`} className="card hover row spread">
        <div className="grow"><h3 style={{ margin: 0 }}>{r.test_title}</h3><div className="small muted">Attempt {r.attempt_number} · {fmtDate(r.submitted_at)} · {fmtDuration(r.time_taken_seconds)}{r.auto_submitted ? ' · auto-submitted' : ''}</div></div>
        <div className="row"><span><b style={{ fontSize: '1.1rem' }}>{r.score}</b><span className="muted"> / {r.max_score}</span></span><Badge kind={Number(r.percentage) >= 40 ? 'ok' : 'warn'}>{pct(r.percentage)}</Badge></div></Link>)}</div>
      <Pager page={page} count={d.count} size={10} onPage={setPage} /></>}</Async></div>
}
