import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { BookmarkPlus, Clock, Trophy } from 'lucide-react'
import { api } from '../../lib/api'
import { ResultDetail as RD, Solution } from '../../lib/types'
import { errMsg, fmtDate, fmtDuration, pct, pick, fmtMarks } from '../../lib/util'
import { Alert, Async, Badge, PageHeader, Stat, Tabs, useAsync, useToast } from '../../components/ui'
import { Target, CheckCircle2, XCircle, MinusCircle } from 'lucide-react'

const COLORS = { correct: '#16a34a', incorrect: '#dc2626', unanswered: '#94a3b8', void: '#f59e0b' }
export default function ResultDetail() {
  const { attemptId } = useParams(); const toast = useToast()
  const st = useAsync(() => api<RD>(`/results/${attemptId}/`), [attemptId])
  const [tab, setTab] = useState<'summary' | 'solutions'>('summary')
  const sol = useAsync(() => st.data?.answers_released ? api<{ solutions: Solution[] }>(`/results/${attemptId}/solutions/`) : Promise.resolve(null), [attemptId, st.data?.answers_released])
  const save = async (qid: string) => { try { await api('/questions/saved/', { body: { question: qid } }); toast('Saved', 'ok') } catch (e) { toast(errMsg(e), 'err') } }
  return <Async state={st}>{r => {
    const pieData = [['Correct', r.correct_count, COLORS.correct], ['Incorrect', r.incorrect_count, COLORS.incorrect], ['Unanswered', r.unanswered_count, COLORS.unanswered], ['Not scored', r.void_count, COLORS.void]].filter(x => (x[1] as number) > 0)
    return <div className="stack">
      <PageHeader title={r.test_title} sub={<>Attempt {r.attempt_number} · {fmtDate(r.submitted_at)}{r.auto_submitted ? ' · auto-submitted when time ran out' : ''}</>} actions={<Link to={`/app/tests/${r.test}`} className="btn">View test</Link>} />
      <div className="hero"><div className="cloud c1" /><div className="cloud c2" />
        <div className="row" style={{ gap: '2rem' }}><div><div style={{ opacity: .85 }}>Your score</div><div style={{ fontFamily: 'var(--display)', fontSize: '3rem', fontWeight: 800, lineHeight: 1 }}>{r.score}<span style={{ fontSize: '1.3rem', opacity: .85 }}> / {r.max_score}</span></div></div>
          <div><div style={{ opacity: .85 }}>Percentage</div><div style={{ fontFamily: 'var(--display)', fontSize: '2.2rem', fontWeight: 800 }}>{pct(r.percentage)}</div></div>
          {r.standing.rank != null && <div><div style={{ opacity: .85 }}><Trophy size={14} /> Rank</div><div style={{ fontFamily: 'var(--display)', fontSize: '2.2rem', fontWeight: 800 }}>{r.standing.rank}<span style={{ fontSize: '1rem' }}> / {r.standing.participants}</span></div></div>}</div></div>
      {r.unverified_count > 0 && <Alert kind="warn">{r.unverified_count} question(s) were scored against an AI-suggested answer that has not been verified. Treat those marks as provisional.</Alert>}
      {r.void_count > 0 && <Alert kind="info">{r.void_count} question(s) had no usable answer key and were not scored (no marks gained or lost).</Alert>}
      <div className="grid g4"><Stat icon={<CheckCircle2 size={22} />} value={r.correct_count} label="Correct" /><Stat icon={<XCircle size={22} />} value={r.incorrect_count} label="Incorrect" />
        <Stat icon={<MinusCircle size={22} />} value={r.unanswered_count} label="Unanswered" /><Stat icon={<Target size={22} />} value={r.accuracy ? pct(r.accuracy) : '—'} label="Accuracy" />
        <Stat icon={<Clock size={22} />} value={fmtDuration(r.time_taken_seconds)} label="Time taken" /></div>
      <Tabs value={tab} onChange={setTab} items={[{ id: 'summary', label: 'Summary' }, { id: 'solutions', label: 'Solutions' }]} />
      {tab === 'summary' && <div className="grid g2">
        <div className="card"><h2>Answer breakdown</h2><div className="chart-box"><ResponsiveContainer><PieChart><Pie data={pieData.map(x => ({ name: x[0], value: x[1] }))} dataKey="value" innerRadius={60} outerRadius={95} paddingAngle={3}>{pieData.map(x => <Cell key={x[0] as string} fill={x[2] as string} />)}</Pie><Tooltip /><Legend /></PieChart></ResponsiveContainer></div></div>
        <div className="card"><h2>By subject</h2>{r.subject_breakdown.length === 0 ? <div className="muted small">No subject data.</div> :
          <div className="chart-box"><ResponsiveContainer><BarChart data={r.subject_breakdown}><CartesianGrid strokeDasharray="3 3" stroke="#e0f2fe" /><XAxis dataKey="subject" tick={{ fontSize: 11 }} /><YAxis allowDecimals={false} /><Tooltip /><Legend />
            <Bar dataKey="correct" stackId="a" fill={COLORS.correct} name="Correct" /><Bar dataKey="incorrect" stackId="a" fill={COLORS.incorrect} name="Incorrect" /><Bar dataKey="unanswered" stackId="a" fill={COLORS.unanswered} name="Unanswered" /></BarChart></ResponsiveContainer></div>}</div></div>}
      {tab === 'solutions' && (!r.answers_released ? <Alert kind="info">The answers for this test have not been released yet.</Alert> : <Async state={sol}>{d => !d ? null : <div className="stack-sm">{d.solutions.map(s => <div key={s.position} className="q-card">
        <div className="row spread"><b>Q{s.position}</b><div className="pill-row"><Badge kind={s.outcome === 'correct' ? 'ok' : s.outcome === 'incorrect' ? 'bad' : 'gray'}>{s.outcome}</Badge><span className="small mono">{Number(s.marks_awarded) > 0 ? '+' : ''}{fmtMarks(s.marks_awarded)}</span>
          {s.answer_basis === 'unverified' && <Badge kind="warn">AI answer – unverified</Badge>}</div></div>
        <div className="qtext" style={{ fontSize: '1rem', margin: '.4rem 0' }}>{pick(s)}</div>
        {s.options.map(o => <div key={o.label} className={`opt ${o.label === s.correct_option ? 'right' : o.label === s.selected_option ? 'wrong' : ''}`} style={{ cursor: 'default', minHeight: 0, padding: '.5rem .8rem' }}>
          <span className="lab">{o.label}</span><span>{pick(o)}{o.label === s.selected_option ? '  — your answer' : ''}{o.label === s.correct_option ? '  ✓ correct' : ''}</span></div>)}
        {!s.correct_option && <div className="small muted" style={{ marginTop: '.4rem' }}>No trusted answer is available for this question.</div>}
        {(s.explanation || s.short_explanation) && <div className="small" style={{ marginTop: '.5rem' }}><b>Explanation:</b> {s.explanation || s.short_explanation}</div>}
        {s.question && <button className="btn sm" style={{ marginTop: ".5rem" }} onClick={() => save(s.question)}><BookmarkPlus size={14} />Save</button>}</div>)}</div>}</Async>)}
    </div>
  }}</Async>
}
