import { useState } from 'react'
import { api, Page } from '../../lib/api'
import { fmtDate, fmtDuration, pct } from '../../lib/util'
import { Async, Badge, PageHeader, Pager, useAsync } from '../../components/ui'

export default function Results() {
  const [page, setPage] = useState(1)
  const st = useAsync(() => api<Page<any>>('/admin/results/', { query: { page, page_size: 20 } }), [page])
  return <div className="stack"><PageHeader title="Attempts & results" sub="Completed attempts across all users, newest first." />
    <Async state={st}>{d => <><div className="table-wrap"><table className="t cards"><thead><tr><th>User</th><th>Test</th><th>Score</th><th>%</th><th>Correct / wrong / skipped</th><th>Time</th><th>Submitted</th></tr></thead><tbody>
      {d.results.map(r => <tr key={r.id}><td data-l="User">@{r.username}</td><td data-l="Test">{r.test_title}</td><td data-l="Score">{r.score} / {r.max_score}</td><td data-l="%"><Badge kind={Number(r.percentage) >= 40 ? 'ok' : 'warn'}>{pct(r.percentage)}</Badge></td>
        <td data-l="Breakdown">{r.correct_count} / {r.incorrect_count} / {r.unanswered_count}</td><td data-l="Time">{fmtDuration(r.time_taken_seconds)}</td><td data-l="Submitted">{fmtDate(r.created_at)}</td></tr>)}
      {d.results.length === 0 && <tr><td colSpan={7} className="center muted">No attempts yet.</td></tr>}</tbody></table></div><Pager page={page} count={d.count} size={20} onPage={setPage} /></>}</Async></div>
}
