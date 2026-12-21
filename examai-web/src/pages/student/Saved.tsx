import { useState } from 'react'
import { BookMarked, Trash2 } from 'lucide-react'
import { api, Page } from '../../lib/api'
import { NotebookDetail, Saved as S } from '../../lib/types'
import { errMsg, pick } from '../../lib/util'
import { Async, Badge, Btn, Empty, PageHeader, Pager, useAsync, useDebounced, useToast } from '../../components/ui'

export function QView({ d }: { d: NotebookDetail }) {
  return <><div className="qtext" style={{ fontSize: '1rem', margin: '.4rem 0' }}>{pick(d)}</div>
    {d.options.map(o => <div key={o.label} className={`opt ${d.correct_option === o.label ? 'right' : ''}`} style={{ cursor: 'default', minHeight: 0, padding: '.45rem .8rem' }}><span className="lab">{o.label}</span><span>{pick(o)}{d.correct_option === o.label ? '  ✓' : ''}</span></div>)}
    {!d.answer_released && <div className="small muted" style={{ marginTop: '.4rem' }}>The correct answer is shown once you have finished a test containing this question and answers are released.</div>}
    {d.explanation && <div className="small" style={{ marginTop: '.5rem' }}><b>Explanation:</b> {d.explanation}</div>}</>
}
export default function Saved() {
  const toast = useToast(); const [page, setPage] = useState(1); const [q, setQ] = useState(''); const dq = useDebounced(q)
  const st = useAsync(() => api<Page<S>>('/questions/saved/', { query: { page, page_size: 10, search: dq } }), [page, dq])
  const remove = async (id: string) => { try { await api(`/questions/saved/${id}/`, { method: 'DELETE' }); toast('Removed', 'ok'); st.reload() } catch (e) { toast(errMsg(e), 'err') } }
  return <div className="stack"><PageHeader title="Saved questions" sub="Questions you bookmarked to revise later." />
    <Async state={st}>{d => d.results.length === 0 ? <div className="card"><Empty icon={<BookMarked size={40} />} title="Nothing saved yet">Use the save button on any question in your papers or test solutions.</Empty></div> : <>
      <div className="stack-sm">{d.results.map(s => <div key={s.id} className="q-card"><div className="row spread"><div className="pill-row">{s.detail.subject && <Badge>{s.detail.subject}</Badge>}{s.detail.topic && <Badge kind="gray">{s.detail.topic}</Badge>}</div>
        <Btn className="sm" onClick={() => remove(s.id)} aria-label="Remove from saved"><Trash2 size={15} /></Btn></div><QView d={s.detail} /></div>)}</div><Pager page={page} count={d.count} size={10} onPage={setPage} /></>}</Async></div>
}
