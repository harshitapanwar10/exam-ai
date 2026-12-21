import { useEffect } from 'react'
import { Bell } from 'lucide-react'
import { api, Page } from '../../lib/api'
import { fmtDate } from '../../lib/util'
import { Async, Btn, Empty, PageHeader, useAsync } from '../../components/ui'

type N = { id: string; title: string; message: string; is_read: boolean; created_at: string }
export default function Notifications() {
  const st = useAsync(() => api<Page<N>>('/notifications/', { query: { page_size: 50 } }))
  const markAll = async () => { await api('/notifications/mark-read/', { body: {} }); st.reload() }
  useEffect(() => () => { api('/notifications/mark-read/', { body: {} }).catch(() => {}) }, [])
  return <div className="stack"><PageHeader title="Notifications" actions={<Btn className="sm" onClick={markAll}>Mark all read</Btn>} />
    <Async state={st}>{d => d.results.length === 0 ? <div className="card"><Empty icon={<Bell size={40} />} title="You're all caught up" /></div> :
      <div className="stack-sm">{d.results.map(n => <div key={n.id} className="card" style={n.is_read ? undefined : { borderColor: 'var(--sky-400)' }}><div className="row spread"><b>{n.title}</b><span className="tiny muted">{fmtDate(n.created_at)}</span></div><div className="small">{n.message}</div></div>)}</div>}</Async></div>
}
