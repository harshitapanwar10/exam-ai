import { useState } from 'react'
import { CheckCheck, NotebookPen, RotateCcw } from 'lucide-react'
import { api, Page } from '../../lib/api'
import { Wrong as W } from '../../lib/types'
import { errMsg, fmtDay } from '../../lib/util'
import { Async, Badge, Btn, Empty, PageHeader, Pager, Tabs, useAsync, useToast } from '../../components/ui'
import { QView } from './Saved'

export default function Wrong() {
  const toast = useToast(); const [page, setPage] = useState(1); const [tab, setTab] = useState<'open' | 'resolved'>('open')
  const st = useAsync(() => api<Page<W>>('/questions/wrong-answers/', { query: { page, page_size: 10, resolved: tab === 'resolved' } }), [page, tab])
  const flip = async (w: W) => { try { await api(`/questions/wrong-answers/${w.id}/`, { method: 'PATCH', body: { resolved: !w.resolved } }); st.reload() } catch (e) { toast(errMsg(e), 'err') } }
  return <div className="stack"><PageHeader title="Wrong-answer notebook" sub="Every question you got wrong is collected here automatically." />
    <Tabs value={tab} onChange={t => { setTab(t); setPage(1) }} items={[{ id: 'open', label: 'To revise' }, { id: 'resolved', label: 'Mastered' }]} />
    <Async state={st}>{d => d.results.length === 0 ? <div className="card"><Empty icon={<NotebookPen size={40} />} title={tab === 'open' ? 'Nothing to revise' : 'Nothing marked as mastered'}>{tab === 'open' ? 'Mistakes from your tests will show up here.' : ''}</Empty></div> : <>
      <div className="stack-sm">{d.results.map(w => <div key={w.id} className="q-card"><div className="row spread"><div className="pill-row"><Badge kind="bad">Wrong {w.times_wrong}×</Badge>{w.last_selected_option && <Badge kind="gray">You chose {w.last_selected_option}</Badge>}<span className="tiny muted">{fmtDay(w.last_wrong_at)}</span></div>
        <Btn className="sm" onClick={() => flip(w)}>{w.resolved ? <><RotateCcw size={14} />Revise again</> : <><CheckCheck size={14} />Mark mastered</>}</Btn></div><QView d={w.detail} /></div>)}</div><Pager page={page} count={d.count} size={10} onPage={setPage} /></>}</Async></div>
}
