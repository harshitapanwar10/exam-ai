import { useState } from 'react'
import { Trophy } from 'lucide-react'
import { api } from '../../lib/api'
import { Alert, Async, Badge, Empty, PageHeader, Tabs, useAsync } from '../../components/ui'
import { pct } from '../../lib/util'

type Board = { total_ranked: number; entries: { rank: number; display_name: string; average_percentage: number; tests: number; best_percentage: number; is_you: boolean }[]; you: any; note: string | null; minimum_tests: number }
export default function Leaderboard() {
  const [scope, setScope] = useState<'overall' | 'weekly' | 'monthly'>('overall')
  const st = useAsync(() => api<Board>(`/leaderboards/${scope}/`), [scope])
  return <div className="stack"><PageHeader title="Leaderboard" sub="First attempts on public tests only. Change your visibility in Account settings." />
    <Tabs value={scope} onChange={setScope} items={[{ id: 'overall', label: 'All time' }, { id: 'monthly', label: 'This month' }, { id: 'weekly', label: 'This week' }]} />
    <Async state={st}>{b => <>{b.note && <Alert kind="info">{b.note}</Alert>}
      {b.entries.length === 0 ? <div className="card"><Empty icon={<Trophy size={40} />} title="No ranked students yet">Complete at least {b.minimum_tests} public tests to be ranked.</Empty></div> :
        <div className="table-wrap"><table className="t"><thead><tr><th>#</th><th>Student</th><th>Average</th><th>Best</th><th>Tests</th></tr></thead><tbody>
          {b.entries.map(e => <tr key={e.rank} style={e.is_you ? { background: 'var(--sky-50)' } : undefined}><td><b>{e.rank}</b></td><td>{e.display_name} {e.is_you && <Badge>You</Badge>}</td><td>{pct(e.average_percentage)}</td><td>{pct(e.best_percentage)}</td><td>{e.tests}</td></tr>)}</tbody></table></div>}</>}</Async></div>
}
