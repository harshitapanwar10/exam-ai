import { Link } from 'react-router-dom'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { BookMarked, CheckCircle2, ClipboardList, FileText, FileUp, NotebookPen, Target, TrendingUp } from 'lucide-react'
import { api, Page } from '../../lib/api'
import { Dashboard as D, Paper } from '../../lib/types'
import { fmtDay, pct, statusLabel } from '../../lib/util'
import { Async, Badge, Empty, Stat, useAsync } from '../../components/ui'
import { useAuth } from '../../lib/auth'

export default function Dashboard() {
  const { user } = useAuth()
  const dash = useAsync(() => api<D>('/users/me/dashboard/'))
  const hist = useAsync(() => api<{ results: any[] }>('/analytics/history/').then(r => r.results))
  const papers = useAsync(() => api<Page<Paper>>('/papers/', { query: { page_size: 4, ordering: '-created_at' } }))
  return <div className="stack">
    <div className="hero"><div className="cloud c1" /><div className="cloud c2" /><div className="cloud c3" />
      <h1>Welcome, {user?.full_name.split(' ')[0]} 👋</h1>
      <p>Upload a question paper, take it as a timed test, and see exactly where to improve.</p>
      <div className="row"><Link to="/app/upload" className="btn" style={{ color: 'var(--sky-700)' }}><FileUp size={18} />Upload question paper</Link>
        <Link to="/app/tests" className="btn ghost" style={{ color: '#fff', borderColor: 'rgba(255,255,255,.6)' }}>Browse tests</Link></div></div>
    <Async state={dash}>{d => <div className="grid g4">
      <Stat icon={<FileText size={22} />} value={d.papers_uploaded} label="Papers uploaded" />
      <Stat icon={<ClipboardList size={22} />} value={d.tests_completed} label="Tests completed" />
      <Stat icon={<Target size={22} />} value={d.average_percentage ? pct(d.average_percentage) : '—'} label="Average score" />
      <Stat icon={<NotebookPen size={22} />} value={d.wrong_answers} label="In wrong-answer notebook" />
      <Stat icon={<BookMarked size={22} />} value={d.saved_questions} label="Saved questions" />
      <Stat icon={<CheckCircle2 size={22} />} value={d.attempts} label="Attempts started" />
      {d.last_result && <Link to={`/app/results/${d.last_result.attempt_id}`} className="card hover tint" style={{ gridColumn: 'span 2' }}>
        <div className="small muted">Latest result</div><h3 style={{ margin: '.2rem 0' }}>{d.last_result.test}</h3>
        <div className="row"><Badge kind={Number(d.last_result.percentage) >= 40 ? 'ok' : 'warn'}>{pct(d.last_result.percentage)}</Badge><span className="small muted">{fmtDay(d.last_result.at)}</span></div></Link>}
    </div>}</Async>
    <div className="grid g2">
      <div className="card"><div className="row spread"><h2><TrendingUp size={18} style={{ verticalAlign: '-3px' }} /> Score trend</h2><Link to="/app/analytics" className="small">Full analytics</Link></div>
        <Async state={hist}>{h => h.length < 2 ? <Empty title="Not enough data yet">Finish at least two tests to see your trend.</Empty> :
          <div className="chart-box"><ResponsiveContainer><AreaChart data={[...h].reverse().map((r, i) => ({ n: i + 1, pct: Number(r.percentage), name: r.test_title }))}>
            <defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#38bdf8" stopOpacity={.5} /><stop offset="1" stopColor="#38bdf8" stopOpacity={0} /></linearGradient></defs>
            <CartesianGrid strokeDasharray="3 3" stroke="#e0f2fe" /><XAxis dataKey="n" tick={{ fontSize: 12 }} /><YAxis domain={[0, 100]} tick={{ fontSize: 12 }} unit="%" />
            <Tooltip formatter={(v: any) => [`${v}%`, 'Score']} labelFormatter={(_, p) => p?.[0]?.payload?.name} /><Area type="monotone" dataKey="pct" stroke="#0284c7" strokeWidth={3} fill="url(#g)" /></AreaChart></ResponsiveContainer></div>}</Async></div>
      <div className="card"><div className="row spread"><h2>Recent papers</h2><Link to="/app/papers" className="small">View all</Link></div>
        <Async state={papers}>{p => p.results.length === 0 ? <Empty title="No papers yet">Upload your first question paper to get started.</Empty> :
          <div className="stack-sm">{p.results.map(x => <Link key={x.id} to={`/app/papers/${x.id}`} className="row spread" style={{ color: 'inherit' }}>
            <div className="grow"><b>{x.title}</b><div className="tiny muted">{fmtDay(x.created_at)} · {x.questions_found} questions</div></div><Badge kind={x.status === 'failed' ? 'bad' : x.status === 'awaiting_verification' || x.status === 'approved' ? 'ok' : ''}>{statusLabel(x.status)}</Badge></Link>)}</div>}</Async></div>
    </div></div>
}
