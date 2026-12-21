import { useState } from 'react'
import { Link } from 'react-router-dom'
import { FileUp, FileText } from 'lucide-react'
import { api, Page } from '../../lib/api'
import { Paper } from '../../lib/types'
import { fmtDay, statusLabel } from '../../lib/util'
import { Async, Badge, Bar, Empty, PageHeader, Pager, useAsync, useDebounced } from '../../components/ui'

export const paperKind = (s: string) => s === 'failed' ? 'bad' : ['awaiting_verification', 'approved', 'published'].includes(s) ? 'ok' : 'warn'
export default function Papers() {
  const [page, setPage] = useState(1); const [q, setQ] = useState(''); const dq = useDebounced(q)
  const st = useAsync(() => api<Page<Paper>>('/papers/', { query: { page, search: dq, ordering: '-created_at', page_size: 10 } }), [page, dq])
  return <div className="stack">
    <PageHeader title="My uploaded papers" sub="Only you can see these." actions={<Link className="btn primary" to="/app/upload"><FileUp size={18} />Upload</Link>} />
    <input className="input" placeholder="Search by title…" value={q} onChange={e => { setQ(e.target.value); setPage(1) }} aria-label="Search papers" />
    <Async state={st}>{d => d.results.length === 0 ? <div className="card"><Empty icon={<FileText size={40} />} title={dq ? 'No matching papers' : 'No papers yet'}>{!dq && <Link to="/app/upload">Upload your first question paper</Link>}</Empty></div> :
      <><div className="grid g2">{d.results.map(p => <Link key={p.id} to={`/app/papers/${p.id}`} className="card hover stack-sm">
        <div className="row spread"><h3 style={{ margin: 0 }}>{p.title}</h3><Badge kind={paperKind(p.status)}>{statusLabel(p.status)}</Badge></div>
        <div className="small muted">{fmtDay(p.created_at)} · {p.file_format.toUpperCase()} · {p.page_count || '?'} pages</div>
        {['queued', 'processing', 'uploaded'].includes(p.status) ? <><Bar value={p.progress_percent} /><div className="tiny muted">{p.current_step || 'Waiting…'} ({p.progress_percent}%)</div></>
          : <div className="small"><b>{p.questions_found}</b> questions{p.questions_flagged ? <> · <span style={{ color: 'var(--warn)' }}>{p.questions_flagged} need checking</span></> : null}</div>}
      </Link>)}</div><Pager page={page} count={d.count} size={10} onPage={setPage} /></>}</Async></div>
}
