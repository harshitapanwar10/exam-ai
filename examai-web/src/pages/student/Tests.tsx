import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ClipboardList, Clock, ListChecks, Star } from 'lucide-react'
import { api, Page } from '../../lib/api'
import { Test } from '../../lib/types'
import { statusLabel } from '../../lib/util'
import { Async, Badge, Empty, PageHeader, Pager, Tabs, useAsync, useDebounced } from '../../components/ui'

export const testKind = (s: string) => s === 'published' ? 'ok' : s === 'rejected' ? 'bad' : s === 'pending_approval' ? 'warn' : 'gray'
export const TestCard = ({ t }: { t: Test }) => <Link to={`/app/tests/${t.id}`} className="card hover stack-sm">
  <div className="row spread"><h3 style={{ margin: 0 }}>{t.title}</h3>{t.is_bookmarked && <Star size={16} fill="#f59e0b" color="#f59e0b" />}</div>
  <div className="row small muted"><span><ListChecks size={14} style={{ verticalAlign: '-2px' }} /> {t.question_count} questions</span><span><Clock size={14} style={{ verticalAlign: '-2px' }} /> {t.duration_minutes} min</span><span>{t.total_marks} marks</span></div>
  <div className="pill-row"><Badge kind={testKind(t.publication_status)}>{statusLabel(t.publication_status)}</Badge><Badge kind="gray">{t.visibility}</Badge>{t.is_owner && <Badge>Created by you</Badge>}</div></Link>

export default function Tests() {
  const [tab, setTab] = useState<'mine' | 'public' | 'saved'>('mine'); const [page, setPage] = useState(1); const [q, setQ] = useState(''); const dq = useDebounced(q)
  const st = useAsync(() => api<Page<Test>>('/tests/', { query: { page, page_size: 12, search: dq, ordering: '-created_at', ...(tab === 'mine' ? { mine: true } : tab === 'public' ? { visibility: 'public', mine: false } : { bookmarked: true }) } }), [tab, page, dq])
  return <div className="stack">
    <PageHeader title="Test series" sub="Take your own tests or practise public ones." actions={<Link to="/app/upload" className="btn primary">Create from paper</Link>} />
    <Tabs value={tab} onChange={t => { setTab(t); setPage(1) }} items={[{ id: 'mine', label: 'My tests' }, { id: 'public', label: 'Public tests' }, { id: 'saved', label: 'Bookmarked' }]} />
    <input className="input" placeholder="Search tests…" value={q} onChange={e => { setQ(e.target.value); setPage(1) }} aria-label="Search tests" />
    <Async state={st}>{d => d.results.length === 0 ? <div className="card"><Empty icon={<ClipboardList size={40} />} title="No tests here yet">{tab === 'mine' ? <>Upload a paper and create your first test.</> : 'Nothing to show.'}</Empty></div> :
      <><div className="grid g2">{d.results.map(t => <TestCard key={t.id} t={t} />)}</div><Pager page={page} count={d.count} size={12} onPage={setPage} /></>}</Async></div>
}
