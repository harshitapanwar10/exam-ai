import { useEffect, useState } from 'react'
import { api } from '../../lib/api'
import { errMsg } from '../../lib/util'
import { Alert, Async, Badge, Btn, PageHeader, useAsync, useToast } from '../../components/ui'

type Prov = { free: boolean; blocked_by_free_only: boolean; quota_paused: boolean; name: string; label: string; configured: boolean; enabled: boolean; model: string | null; is_primary: boolean; is_backup: boolean; requests_today: number; daily_limit: number | null; requests_30d: number; failed_30d: number; estimated_tokens_30d: number; estimated_cost_usd_30d: number | null; cost_note: string }
type Resources = { jobs_30d: Record<string, number>; failed_jobs: { id: string; paper: string; provider: string; error: string; failed_batches: number; processed: number; total: number; at: string }[];
  cache: { ai_answers_reused_30d: number; ai_answers_asked_30d: number; search_cache_hits_30d: number; search_requests_30d: number; search_cache_days: number; answers_stored: number; answers_with_option: number; answers_trusted: number; answers_generation_failed: number };
  ocr: { papers_30d: number; by_status: Record<string, number>; pages_30d: number; by_method: Record<string, number>; recent_errors: string[] };
  storage: { uploaded_bytes: number; supabase_free_limit_bytes: number };
  quota: { paused: Record<string, number>; cooldown_minutes: number; tavily: { enabled: boolean; used_this_month: number; monthly_budget: number }; wikipedia_enabled: boolean } }
type Overview = { resources: Resources; free_only: { on: boolean; locked_by_server: boolean }; providers: Prov[]; multi_ready: boolean; config: { free_only: boolean; primary_provider: string; backup_provider: string; enabled_providers: string[]; default_mode: string; max_research_attempts: number; daily_request_limits: Record<string, number>; price_per_million_tokens: Record<string, number> };
  stats: Record<string, number>; search: { strategy: string; sources: string[] }; youtube: { configured: boolean } }
const NAMES = ['gemini', 'freeai', 'openai', 'anthropic']

export default function AIEngine() {
  const toast = useToast(); const st = useAsync(() => api<Overview>('/ai/engine/'), [])
  return <div className="stack"><PageHeader title="AI Decision Engine" sub="Which AI providers answer questions, and how they are compared. API keys are never shown here: they are set in Render." />
    <Async state={st}>{d => <Body d={d} reload={st.reload} toast={toast} />}</Async></div>
}

function Body({ d, reload, toast }: { d: Overview; reload: () => void; toast: (m: string, k?: any) => void }) {
  const [cfg, setCfg] = useState(d.config); const [busy, setBusy] = useState(''); const [tests, setTests] = useState<Record<string, { ok: boolean; message: string }>>({})
  useEffect(() => setCfg(d.config), [d])
  const enabled = cfg.enabled_providers.length ? cfg.enabled_providers : d.providers.filter(p => p.configured).map(p => p.name)
  const toggle = (n: string) => setCfg({ ...cfg, enabled_providers: enabled.includes(n) ? enabled.filter(x => x !== n) : [...enabled, n] })
  const save = async () => {
    setBusy('save')
    try { await api('/ai/engine/', { method: 'PATCH', body: { ...cfg, enabled_providers: enabled } }); toast('Saved', 'ok'); reload() } catch (e) { toast(errMsg(e), 'err') } finally { setBusy('') }
  }
  const test = async (n: string) => {
    setBusy('t' + n)
    try { const r = await api<{ ok: boolean; message: string; model?: string }>(`/ai/engine/test/${n}/`, { method: 'POST' }); setTests(t => ({ ...t, [n]: { ok: r.ok, message: r.ok ? `${r.message} Model: ${r.model}` : r.message } })) }
    catch (e) { setTests(t => ({ ...t, [n]: { ok: false, message: errMsg(e) } })) } finally { setBusy('') }
  }
  const num = (m: Record<string, number>, n: string, on: (v: Record<string, number>) => void, e: string) => {
    const v = { ...m }; if (e === '') delete v[n]; else v[n] = Number(e); on(v)
  }
  const s = d.stats
  return <>
    <div className="grid-auto">{[['Answered by AI', s.answered], ['Verified with sources', s.verified_with_sources], ['AI agreement (not verified)', s.ai_agreement], ['Provider disagreements', s.provider_disagreements],
      ['Conflicting sources', s.conflicting_sources], ['Uncertain / manual review', s.uncertain], ['Failed requests (30 days)', s.failed_requests_30d]].map(([l, v]) =>
      <div key={String(l)} className="card stat"><div><b>{v as number}</b><span>{l}</span></div></div>)}</div>
    <div className="card stack-sm"><div className="row spread" style={{ flexWrap: 'wrap' }}><b>Free-only mode: {d.free_only.on ? 'ON' : 'OFF'}</b>
        <label className="row" style={{ gap: '.4rem' }}><input type="checkbox" checked={cfg.free_only || d.free_only.locked_by_server} disabled={d.free_only.locked_by_server} onChange={e => setCfg({ ...cfg, free_only: e.target.checked })} />Block all paid providers</label></div>
      <div className="small muted">{d.free_only.on ? 'Paid providers (OpenAI, Claude) never receive a request, even if their keys are set. Students are never charged.' : 'Paid providers can be used. Every request to them may cost money on YOUR provider account.'}{d.free_only.locked_by_server && ' This is locked ON by the server setting FREE_ONLY_MODE in Render; the owner must change it there first.'}</div></div>
    <div className="card stack-sm"><b>Providers</b>
      {!d.multi_ready && <Alert kind="info">Multi-AI verification needs at least two enabled providers with keys. Today only providers marked “key found” can be used.</Alert>}
      {d.providers.map(p => <div key={p.name} className="card flat stack-sm">
        <div className="row spread" style={{ flexWrap: 'wrap' }}><b>{p.label}</b>
          <div className="pill-row"><Badge kind={p.free ? 'ok' : 'warn'}>{p.free ? 'free' : 'paid'}</Badge><Badge kind={p.configured ? 'ok' : 'gray'}>{p.configured ? 'key found' : 'no key'}</Badge>{p.blocked_by_free_only && <Badge kind="bad">blocked by free-only mode</Badge>}{p.quota_paused && <Badge kind="warn">free quota used up – paused</Badge>}{p.configured && !p.blocked_by_free_only && <Badge kind={p.enabled ? 'ok' : 'warn'}>{p.enabled ? 'enabled' : 'switched off'}</Badge>}
            {p.is_primary && <Badge>primary</Badge>}{p.is_backup && <Badge kind="gray">backup</Badge>}</div></div>
        <div className="small muted">{p.model ? `Model: ${p.model}` : 'Model is chosen automatically when a key is added.'} · Requests today: {p.requests_today}{p.daily_limit ? ` of ${p.daily_limit}` : ''} · Last 30 days: {p.requests_30d} ({p.failed_30d} failed) · ≈{p.estimated_tokens_30d.toLocaleString()} tokens{p.estimated_cost_usd_30d != null ? ` ≈ $${p.estimated_cost_usd_30d}` : ''}</div>
        <div className="tiny muted">{p.cost_note}{!p.configured && p.name !== 'gemini' && ` To add it: Render → exam-ai-ocr → Environment → ${p.name.toUpperCase()}_API_KEY.`}</div>
        <div className="row" style={{ flexWrap: 'wrap' }}>
          <label className="row" style={{ gap: '.3rem' }}><input type="checkbox" disabled={!p.configured || p.blocked_by_free_only} checked={p.configured && !p.blocked_by_free_only && enabled.includes(p.name)} onChange={() => toggle(p.name)} />Enabled</label>
          <label className="row" style={{ gap: '.3rem' }}>Daily request limit <input className="input" style={{ width: 90 }} inputMode="numeric" placeholder="none" value={cfg.daily_request_limits[p.name] ?? ''} onChange={e => num(cfg.daily_request_limits, p.name, v => setCfg({ ...cfg, daily_request_limits: v }), e.target.value)} /></label>
          <label className="row" style={{ gap: '.3rem' }}>Price per 1M tokens (USD, optional) <input className="input" style={{ width: 90 }} inputMode="decimal" placeholder="—" value={cfg.price_per_million_tokens[p.name] ?? ''} onChange={e => num(cfg.price_per_million_tokens, p.name, v => setCfg({ ...cfg, price_per_million_tokens: v }), e.target.value)} /></label>
          <Btn className="sm" busy={busy === 't' + p.name} disabled={!p.configured || p.blocked_by_free_only} onClick={() => test(p.name)}>Test connection</Btn></div>
        {tests[p.name] && <Alert kind={tests[p.name].ok ? 'ok' : 'err'}>{tests[p.name].message}</Alert>}</div>)}
    </div>
    <div className="card stack-sm"><b>Decision settings</b>
      <div className="row" style={{ flexWrap: 'wrap' }}>
        {(['primary_provider', 'backup_provider'] as const).map(k => <label key={k} className="field"><span className="flabel">{k === 'primary_provider' ? 'Primary AI provider' : 'Backup AI provider'}</span>
          <select className="input" value={cfg[k]} onChange={e => setCfg({ ...cfg, [k]: e.target.value })}><option value="">Automatic</option>{NAMES.map(n => <option key={n} value={n}>{n}</option>)}</select></label>)}
        <label className="field"><span className="flabel">Default decision mode</span>
          <select className="input" value={cfg.default_mode} onChange={e => setCfg({ ...cfg, default_mode: e.target.value })}><option value="fast">Fast answer</option><option value="research">Research answer</option><option value="multi">Multi-AI verification</option></select></label>
        <label className="field"><span className="flabel">Max re-checks per disputed question</span>
          <select className="input" value={cfg.max_research_attempts} onChange={e => setCfg({ ...cfg, max_research_attempts: Number(e.target.value) })}>{[1, 2, 3].map(n => <option key={n}>{n}</option>)}</select></label></div>
      <div><Btn variant="primary" busy={busy === 'save'} onClick={save}>Save settings</Btn></div></div>
    <Resources r={d.resources} resume={async n => { try { await api(`/ai/engine/resume/${n}/`, { method: 'POST' }); toast('Provider resumed (free providers only)', 'ok'); reload() } catch (e) { toast(errMsg(e), 'err') } }} />
    <div className="card stack-sm"><b>Research sources</b>
      <div className="small">Web evidence: {d.search.sources.length ? d.search.sources.join(', ') : 'none'} (strategy: {d.search.strategy}). To test Gemini, Wikipedia and Google Search together, open any paper’s answer key and press “Test AI connection”.</div>
      <div className="small">YouTube API: {d.youtube.configured ? 'key found (video research arrives in the next phase)' : 'not configured (optional, free quota)'}.</div></div>
  </>
}

const mb = (b: number) => b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : `${(b / 1e6).toFixed(1)} MB`

function Resources({ r, resume }: { r: Resources; resume: (n: string) => void }) {
  const paused = Object.entries(r.quota.paused)
  return <div className="stack">
    {paused.length > 0 && <Alert kind="warn">{paused.map(([n, m]) => <div key={n} className="row spread"><span><b>{n}</b>: free quota used up, paused for about {m} more minute(s). EXAMAI will not switch to a paid provider.</span><Btn className="sm" onClick={() => resume(n)}>Ask it again now</Btn></div>)}</Alert>}
    <div className="grid-auto">
      <div className="card stat"><div><b>{r.cache.ai_answers_reused_30d}</b><span>AI answers reused from cache (30 days) of {r.cache.ai_answers_asked_30d} asked</span></div></div>
      <div className="card stat"><div><b>{r.cache.search_cache_hits_30d}</b><span>web searches served from cache ({r.cache.search_requests_30d} real requests)</span></div></div>
      <div className="card stat"><div><b>{r.cache.answers_with_option}</b><span>stored answers ({r.cache.answers_trusted} verified, {r.cache.answers_generation_failed} failed)</span></div></div>
      <div className="card stat"><div><b>{mb(r.storage.uploaded_bytes)}</b><span>uploaded papers (Supabase free storage: {mb(r.storage.supabase_free_limit_bytes)})</span></div></div></div>
    <div className="card stack-sm"><b>Background jobs (30 days)</b>
      <div className="small muted">{Object.keys(r.jobs_30d).length ? Object.entries(r.jobs_30d).map(([k, v]) => `${k}: ${v}`).join(' · ') : 'No answer-generation jobs yet.'}</div>
      {r.failed_jobs.length > 0 ? r.failed_jobs.map(j => <div key={j.id} className="card flat small"><b>{j.paper}</b> <span className="muted">({j.provider || 'no provider'}, {j.processed}/{j.total} done, {j.failed_batches} failed batch(es))</span><div style={{ color: 'var(--bad)' }}>{j.error || 'Some batches failed.'}</div></div>)
        : <div className="small muted">No failed jobs.</div>}</div>
    <div className="card stack-sm"><b>OCR and PDF processing (30 days)</b>
      <div className="small">{r.ocr.papers_30d} paper(s), {r.ocr.pages_30d} page(s). By status: {Object.entries(r.ocr.by_status).map(([k, v]) => `${k} ${v}`).join(', ') || '—'}. By method: {Object.entries(r.ocr.by_method).map(([k, v]) => `${k} ${v}`).join(', ') || '—'}.</div>
      {r.ocr.recent_errors.map((e, i) => <div key={i} className="small" style={{ color: 'var(--bad)' }}>{e}</div>)}<div className="tiny muted">OCR uses free open-source Tesseract on your own Render server, so it has no per-page charge.</div></div>
    <div className="card stack-sm"><b>Search quotas</b>
      <div className="small">Wikipedia: {r.quota.wikipedia_enabled ? 'on (free, no key)' : 'off'} · Tavily: {r.quota.tavily.enabled ? `${r.quota.tavily.used_this_month} of ${r.quota.tavily.monthly_budget} free credits used this month` : 'not configured (optional)'} · Pause after a free limit is hit: {r.quota.cooldown_minutes} minutes.</div></div>
  </div>
}
