import { ReactNode, useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom'
import { BarChart3, Bell, BookMarked, ClipboardList, FileText, FileUp, Gauge, GraduationCap, History, LayoutDashboard, LogOut, Menu, NotebookPen, ShieldCheck, Trophy, UserCog, Users, Activity, FileCheck2, ListChecks, KeyRound, Flag, Home, Server, Settings2, Library } from 'lucide-react'
import { useAuth } from '../lib/auth'
import { api } from '../lib/api'
import { Modal } from './ui'

export const Brand = ({ admin }: { admin?: boolean }) => (
  <Link to={admin ? '/admin' : '/'} className="brand"><img src="/icon.svg" className="logo" alt="" />
    <span>EXAM<em>AI</em></span>{admin && <span className="admin-tag">ADMIN</span>}</Link>)

type Item = { to: string; label: string; icon: ReactNode; end?: boolean }
const student: Item[] = [
  { to: '/app', label: 'Dashboard', icon: <LayoutDashboard size={19} />, end: true },
  { to: '/app/upload', label: 'Upload paper', icon: <FileUp size={19} /> },
  { to: '/app/papers', label: 'My papers', icon: <FileText size={19} /> },
  { to: '/app/tests', label: 'Test series', icon: <ClipboardList size={19} /> },
  { to: '/app/results', label: 'My results', icon: <History size={19} /> },
  { to: '/app/analytics', label: 'Performance', icon: <BarChart3 size={19} /> },
  { to: '/app/saved', label: 'Saved questions', icon: <BookMarked size={19} /> },
  { to: '/app/wrong', label: 'Wrong answers', icon: <NotebookPen size={19} /> },
  { to: '/app/leaderboard', label: 'Leaderboard', icon: <Trophy size={19} /> },
  { to: '/app/notifications', label: 'Notifications', icon: <Bell size={19} /> },
  { to: '/app/settings', label: 'Account settings', icon: <UserCog size={19} /> },
]
const tabs: Item[] = [student[0], student[2], student[3], student[4]]

export function StudentShell() {
  const { user, logout } = useAuth(); const nav = useNavigate(); const [more, setMore] = useState(false)
  const out = async () => { await logout(); nav('/login') }
  const [note, setNote] = useState('')
  useEffect(() => { api<any>('/site/', { auth: false }).then(d => setNote(d?.announcement || '')).catch(() => {}) }, [])
  return <div className="shell">
    <aside className="side"><Brand />
      {student.map(i => <NavLink key={i.to} to={i.to} end={i.end} className="nav-a">{i.icon}{i.label}</NavLink>)}
      <div style={{ flex: 1 }} />
      <div className="small muted" style={{ padding: '.4rem .8rem' }}>Signed in as <b>{user?.username}</b></div>
      <button className="nav-a" style={{ border: 0, background: 'none', cursor: 'pointer', font: 'inherit' }} onClick={out}><LogOut size={19} />Log out</button>
    </aside>
    <div className="main">
      <header className="topbar"><Brand /><Link to="/app/notifications" aria-label="Notifications" className="btn ghost sm"><Bell size={20} /></Link></header>
      <main className="page">{note && <div className="alert info" role="status" style={{ marginBottom: '1rem' }}>{note}</div>}<Outlet /></main>
      <nav className="tabbar" aria-label="Main">
        {tabs.map(i => <NavLink key={i.to} to={i.to} end={i.end}>{i.icon}{i.label.split(' ').pop()}</NavLink>)}
        <button onClick={() => setMore(true)} aria-label="More"><Menu size={19} />More</button>
      </nav>
    </div>
    {more && <Modal sheet title="More" onClose={() => setMore(false)}><div className="stack-sm" onClick={() => setMore(false)}>
      {student.filter(i => !tabs.includes(i)).map(i => <NavLink key={i.to} to={i.to} className="nav-a">{i.icon}{i.label}</NavLink>)}
      <button className="nav-a" style={{ border: 0, background: 'none', font: 'inherit', width: '100%' }} onClick={out}><LogOut size={19} />Log out</button></div></Modal>}
  </div>
}

const adminItems: (Item & { full?: boolean })[] = [
  { to: '/admin', label: 'Overview', icon: <Gauge size={19} />, end: true },
  { to: '/admin/users', label: 'Users', icon: <Users size={19} /> },
  { to: '/admin/papers', label: 'Uploaded papers', icon: <FileText size={19} /> },
  { to: '/admin/tests', label: 'Test series', icon: <ListChecks size={19} /> },
  { to: '/admin/results', label: 'Attempts & results', icon: <FileCheck2 size={19} /> },
  { to: '/admin/activity', label: 'Activity logs', icon: <Activity size={19} /> },
  { to: '/admin/reports', label: 'Reports', icon: <Flag size={19} /> },
  { to: '/admin/ai', label: 'AI Decision Engine', icon: <Gauge size={19} />, full: true },
  { to: '/admin/library', label: 'Reference library', icon: <Library size={19} />, full: true },
  { to: '/admin/system', label: 'System health', icon: <Server size={19} />, full: true },
  { to: '/admin/settings', label: 'Website settings', icon: <Settings2 size={19} />, full: true },
  { to: '/admin/staff', label: 'Staff & permissions', icon: <KeyRound size={19} />, full: true },
]
export function AdminShell() {
  const { user, logout } = useAuth(); const nav = useNavigate(); const [more, setMore] = useState(false)
  const full = user?.role === 'administrator' || user?.role === 'superuser'
  const items = adminItems.filter(i => !i.full || full)
  const out = async () => { await logout(); nav('/admin/login') }
  return <div className="shell admin">
    <aside className="side"><Brand admin />
      {items.map(i => <NavLink key={i.to} to={i.to} end={i.end} className="nav-a">{i.icon}{i.label}</NavLink>)}
      <div style={{ flex: 1 }} />
      <div className="small" style={{ padding: '.4rem .8rem', color: '#8fb3d6' }}>{user?.username} · {user?.role}</div>
      <button className="nav-a" style={{ border: 0, background: 'none', cursor: 'pointer', font: 'inherit' }} onClick={out}><LogOut size={19} />Log out</button>
    </aside>
    <div className="main">
      <header className="topbar"><Brand admin /><button className="btn ghost sm" style={{ color: '#fff' }} onClick={() => setMore(true)} aria-label="Menu"><Menu size={22} /></button></header>
      <main className="page"><Outlet /></main>
    </div>
    {more && <Modal sheet title="Admin menu" onClose={() => setMore(false)}><div className="stack-sm" onClick={() => setMore(false)}>
      {items.map(i => <NavLink key={i.to} to={i.to} end={i.end} className="nav-a" style={{ color: 'var(--ink-2)' }}>{i.icon}{i.label}</NavLink>)}
      <button className="nav-a" style={{ border: 0, background: 'none', font: 'inherit', width: '100%', color: 'var(--ink-2)' }} onClick={out}><LogOut size={19} />Log out</button></div></Modal>}
  </div>
}
