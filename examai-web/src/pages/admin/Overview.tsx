import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, Cell, Pie, PieChart, Legend } from 'recharts'
import { Activity, ClipboardList, FileText, HelpCircle, ShieldAlert, UserCheck, Users } from 'lucide-react'
import { api } from '../../lib/api'
import { fmtDay, statusLabel } from '../../lib/util'
import { Async, PageHeader, Stat, useAsync } from '../../components/ui'

export default function Overview() {
  const st = useAsync(() => api<any>('/admin/stats/'))
  return <div className="stack"><PageHeader title="Overview" sub="Live numbers from the database." />
    <Async state={st}>{s => {
      const papers = Object.entries(s.papers as Record<string, number>).filter(([, v]) => v > 0).map(([k, v]) => ({ name: statusLabel(k), value: v }))
      const COL = ['#0ea5e9', '#38bdf8', '#16a34a', '#f59e0b', '#dc2626', '#7c3aed', '#64748b', '#0284c7']
      return <>
        <div className="grid g4">
          <Stat icon={<Users size={22} />} value={s.users.total} label="Registered users" /><Stat icon={<UserCheck size={22} />} value={s.users.active} label="Active (30 days)" />
          <Stat icon={<FileText size={22} />} value={s.totals.uploaded_papers} label="Uploaded PDFs" /><Stat icon={<HelpCircle size={22} />} value={s.totals.extracted_questions} label="Extracted questions" />
          <Stat icon={<ClipboardList size={22} />} value={s.totals.test_series} label="Test series" /><Stat icon={<Activity size={22} />} value={s.totals.attempts} label="Tests attempted" />
          <Stat icon={<ShieldAlert size={22} />} value={s.reports_open} label="Open reports" /><Stat icon={<Users size={22} />} value={s.users.suspended} label="Suspended accounts" /></div>
        <div className="grid g2">
          <div className="card"><h2>Daily registrations (30 days)</h2><div className="chart-box"><ResponsiveContainer><AreaChart data={s.registrations.daily_last_30_days.map((r: any) => ({ d: fmtDay(r.date).slice(0, 6), n: r.count }))}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e0f2fe" /><XAxis dataKey="d" tick={{ fontSize: 11 }} /><YAxis allowDecimals={false} /><Tooltip /><Area type="monotone" dataKey="n" name="Registrations" stroke="#0284c7" fill="#bae6fd" strokeWidth={2} /></AreaChart></ResponsiveContainer></div></div>
          <div className="card"><h2>Monthly registrations</h2><div className="chart-box"><ResponsiveContainer><BarChart data={s.registrations.monthly_last_12_months.map((r: any) => ({ m: new Date(r.month).toLocaleDateString(undefined, { month: 'short', year: '2-digit' }), n: r.count }))}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e0f2fe" /><XAxis dataKey="m" tick={{ fontSize: 11 }} /><YAxis allowDecimals={false} /><Tooltip /><Bar dataKey="n" name="Registrations" fill="#0ea5e9" radius={[8, 8, 0, 0]} /></BarChart></ResponsiveContainer></div></div>
          <div className="card"><h2>Papers by status</h2>{papers.length === 0 ? <div className="muted small">No papers uploaded yet.</div> : <div className="chart-box"><ResponsiveContainer><PieChart><Pie data={papers} dataKey="value" innerRadius={55} outerRadius={90} paddingAngle={2}>{papers.map((_, i) => <Cell key={i} fill={COL[i % COL.length]} />)}</Pie><Tooltip /><Legend /></PieChart></ResponsiveContainer></div>}</div>
          <div className="card"><h2>Last 24 hours</h2><dl className="kv"><dt>Test attempts started</dt><dd>{s.attempts.last_24h}</dd><dt>Attempts in progress now</dt><dd>{s.attempts.in_progress}</dd><dt>Failed login attempts</dt><dd>{s.failed_logins_last_24h}</dd><dt>AI calls</dt><dd>{s.ai_calls_last_24h}</dd><dt>AI failures</dt><dd>{s.ai_failures_last_24h}</dd></dl></div></div></>
    }}</Async></div>
}
