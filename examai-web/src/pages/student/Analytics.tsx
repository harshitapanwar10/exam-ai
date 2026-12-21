import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, Bar, BarChart, Legend } from 'recharts'
import { BarChart3, Target, Timer, Trophy } from 'lucide-react'
import { api } from '../../lib/api'
import { fmtDay, fmtDuration, pct } from '../../lib/util'
import { Alert, Async, Badge, Bar as PBar, Empty, PageHeader, Stat, useAsync } from '../../components/ui'

type Row = { subject_name?: string; topic_name?: string; correct: number; incorrect: number; unanswered: number; attempted: number; accuracy: number | null; avg_seconds_per_question: number | null }
export default function Analytics() {
  const ov = useAsync(() => api<any>('/analytics/overview/'))
  const subj = useAsync(() => api<{ results: Row[] }>('/analytics/subjects/').then(r => r.results))
  const weak = useAsync(() => api<{ results: (Row & { subject_name: string })[] }>('/analytics/weak-topics/').then(r => r.results))
  const hist = useAsync(() => api<{ results: any[] }>('/analytics/history/').then(r => r.results))
  const imp = useAsync(() => api<any>('/analytics/improvement/'))
  return <div className="stack"><PageHeader title="Performance analytics" sub="Calculated only from your own completed tests." />
    <Async state={ov}>{o => !o.has_data ? <div className="card"><Empty icon={<BarChart3 size={40} />} title="No data yet">Complete a test and your analytics will appear here.</Empty></div> : <>
      <div className="grid g4"><Stat icon={<Trophy size={22} />} value={o.tests_taken} label="Tests taken" /><Stat icon={<Target size={22} />} value={pct(o.average_percentage)} label="Average score" />
        <Stat icon={<Trophy size={22} />} value={pct(o.best_percentage)} label="Best score" /><Stat icon={<Timer size={22} />} value={fmtDuration(o.total_time_seconds)} label="Total time" /></div>
      <div className="grid g2">
        <div className="card"><h2>Score history</h2><Async state={hist}>{h => <div className="chart-box"><ResponsiveContainer><LineChart data={h.map((r, i) => ({ n: i + 1, pct: Number(r.percentage), name: r.test_title, date: fmtDay(r.submitted_at) }))}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e0f2fe" /><XAxis dataKey="n" tick={{ fontSize: 12 }} /><YAxis domain={[0, 100]} unit="%" tick={{ fontSize: 12 }} />
          <Tooltip formatter={(v: any) => [`${v}%`, 'Score']} labelFormatter={(_, p) => `${p?.[0]?.payload?.name} · ${p?.[0]?.payload?.date}`} /><Line type="monotone" dataKey="pct" stroke="#0284c7" strokeWidth={3} dot={{ r: 4 }} /></LineChart></ResponsiveContainer></div>}</Async></div>
        <div className="card"><h2>Questions overview</h2>
          <div className="stack-sm">{[['Correct', o.questions.correct, 'var(--ok)'], ['Incorrect', o.questions.incorrect, 'var(--bad)'], ['Unanswered', o.questions.unanswered, '#94a3b8']].map(([k, v, c]) => {
            const tot = o.questions.correct + o.questions.incorrect + o.questions.unanswered || 1
            return <div key={k as string}><div className="row spread small"><span>{k}</span><b>{v}</b></div><div className="bar"><i style={{ width: `${(v as number) / tot * 100}%`, background: c as string }} /></div></div>
          })}<div className="small muted">Accuracy on attempted questions: <b>{o.questions.accuracy == null ? '—' : pct(o.questions.accuracy)}</b></div></div></div></div>
      <Async state={imp}>{i => i.enough_data ? <Alert kind={i.trend === 'improving' ? 'ok' : i.trend === 'declining' ? 'warn' : 'info'}>Your recent average is {pct(i.recent_average)} vs {pct(i.earlier_average)} earlier ({i.change_points > 0 ? '+' : ''}{i.change_points} points) — trend: <b>{i.trend}</b>.</Alert>
        : <Alert kind="info">Complete {i.minimum_required} tests to see an improvement trend ({i.results_used} so far).</Alert>}</Async>
      <div className="card"><h2>Subject-wise accuracy</h2><Async state={subj}>{s => <div className="chart-box"><ResponsiveContainer><BarChart data={s.map(x => ({ name: x.subject_name, accuracy: x.accuracy ?? 0, attempted: x.attempted }))}>
        <CartesianGrid strokeDasharray="3 3" stroke="#e0f2fe" /><XAxis dataKey="name" tick={{ fontSize: 11 }} /><YAxis domain={[0, 100]} unit="%" /><Tooltip /><Legend /><Bar dataKey="accuracy" name="Accuracy %" fill="#0ea5e9" radius={[8, 8, 0, 0]} /></BarChart></ResponsiveContainer></div>}</Async></div>
      <div className="card"><h2>Topics to revise</h2><Async state={weak}>{w => w.length === 0 ? <div className="small muted">Weak topics appear once you have attempted at least 5 questions in a topic. Tag your papers with subjects and topics to enable this.</div> :
        <div className="stack-sm">{w.map((t, i) => <div key={i}><div className="row spread small"><span><b>{t.topic_name}</b> <span className="muted">· {t.subject_name}</span></span><Badge kind={(t.accuracy ?? 0) < 40 ? 'bad' : 'warn'}>{pct(t.accuracy)}</Badge></div><PBar value={t.accuracy ?? 0} /></div>)}</div>}</Async></div></>}</Async></div>
}
