import { Link, Navigate } from 'react-router-dom'
import { BarChart3, Clock, FileUp, Languages, ShieldCheck, Sparkles } from 'lucide-react'
import { Brand } from '../components/Layout'
import { useAuth } from '../lib/auth'

const features = [
  { i: <FileUp size={22} />, t: 'Upload any paper', d: 'PDF, scanned PDF or photos. Hindi and English questions, options and printed answers are extracted automatically.' },
  { i: <Clock size={22} />, t: 'Real exam experience', d: 'Server-timed tests with question palette, mark for review, auto-submit and instant scoring with negative marking.' },
  { i: <BarChart3 size={22} />, t: 'Know where you stand', d: 'Subject-wise accuracy, weak topics, history and trends built only from your real attempts.' },
  { i: <Languages size={22} />, t: 'Hindi + English', d: 'Built for RPSC, RSSB, REET, CET, Patwar, LDC, Police and more.' },
  { i: <ShieldCheck size={22} />, t: 'Honest answers', d: 'Every answer shows where it came from. Unverified AI suggestions are never presented as official.' },
  { i: <Sparkles size={22} />, t: 'Wrong-answer notebook', d: 'Mistakes are collected automatically so you can revise exactly what you got wrong.' },
]
export default function Landing() {
  const { user } = useAuth()
  if (user) return <Navigate to="/app" replace />
  return <div className="public">
    <header className="pub-top"><Brand /><div className="row"><Link to="/login" className="btn">Log in</Link><Link to="/register" className="btn primary">Create account</Link></div></header>
    <section className="landing-hero">
      <div className="stack">
        <span className="badge">Rajasthan government exam preparation</span>
        <h1>Turn any question paper into an <span className="grad">online test</span></h1>
        <p className="muted" style={{ fontSize: '1.1rem' }}>Upload a PDF, get a timed exam in minutes, and track your progress. Works on your laptop and your phone.</p>
        <div className="row"><Link to="/register" className="btn primary">Start free</Link><Link to="/login" className="btn">I already have an account</Link></div>
      </div>
      <div className="hero" aria-hidden><div className="cloud c1" /><div className="cloud c2" /><div className="cloud c3" />
        <h2>REET Mock Test</h2><p>Question 12 of 150</p>
        <div className="card" style={{ color: 'var(--ink)', marginTop: '.8rem' }}><div className="qtext" style={{ fontSize: '1rem' }}>राजस्थान की राजधानी क्या है?</div>
          {['जयपुर', 'जोधपुर', 'उदयपुर', 'कोटा'].map((o, i) => <div key={o} className={`opt ${i === 0 ? 'sel' : ''}`} style={{ cursor: 'default' }}><span className="lab">{'ABCD'[i]}</span>{o}</div>)}</div></div>
    </section>
    <section style={{ maxWidth: 1120, margin: '0 auto', padding: '1rem 1.25rem 3rem', width: '100%' }}>
      <div className="grid g3">{features.map(f => <div key={f.t} className="card feature"><div className="ico">{f.i}</div><div><h3>{f.t}</h3><p className="muted small" style={{ margin: 0 }}>{f.d}</p></div></div>)}</div>
    </section>
  </div>
}
