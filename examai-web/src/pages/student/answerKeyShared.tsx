import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ListChecks, Sparkles } from 'lucide-react'
import { api } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { AnswerStatus } from '../../lib/types'
import { errMsg } from '../../lib/util'
import { Alert, Bar, Btn, useToast } from '../../components/ui'

/** Live answer-key status for one paper. Polls every 2.5 s while an AI job is queued/running. */
export function useAnswerStatus(paperId: string | undefined, onDone?: () => void) {
  const [st, setSt] = useState<AnswerStatus | null>(null)
  const load = useCallback(async () => { if (!paperId) return null; try { const d = await api<AnswerStatus>(`/ai/papers/${paperId}/answer-status/`); setSt(d); return d } catch { return null } }, [paperId])
  useEffect(() => { load() }, [load])
  const active = st?.job?.status === 'queued' || st?.job?.status === 'running'
  useEffect(() => {
    if (!active) return
    const t = setInterval(async () => { const d = await load(); if (d && d.job && d.job.status !== 'queued' && d.job.status !== 'running') onDone?.() }, 2500)
    return () => clearInterval(t)
  }, [active, load]) // eslint-disable-line
  return { st, reload: load, active }
}

const MODE_KEY = 'examai:ai-mode'
export const getMode = (): string => { try { return localStorage.getItem(MODE_KEY) || '' } catch { return '' } }
const MODES: [string, string, string][] = [
  ['fast', 'Fast answer', 'One AI, no web search. Quickest; best for simple questions.'],
  ['research', 'Research answer', 'One AI plus web evidence (Wikipedia / official pages). Source links only when a page really supports the answer.'],
  ['multi', 'Multi-AI verification', 'Every configured AI answers on its own and they are compared; disagreements are researched. Best for hard questions. Uses more AI requests.']]

export function ModePicker({ st }: { st: AnswerStatus }) {
  const [mode, setMode] = useState(getMode() || st.ai.default_mode || 'research')
  const set = (m: string) => { setMode(m); try { localStorage.setItem(MODE_KEY, m) } catch { /* private mode */ } }
  const multiOk = !!st.ai.multi_ready
  const cur = MODES.find(m => m[0] === mode) ?? MODES[1]
  return <div className="stack-sm"><label className="field"><span className="flabel">How should the AI decide?</span>
    <select className="input" value={mode} onChange={e => set(e.target.value)} aria-label="Decision mode">
      {MODES.map(([v, l]) => <option key={v} value={v} disabled={v === 'multi' && !multiOk}>{l}{v === 'multi' && !multiOk ? ' (needs 2 AI providers)' : ''}</option>)}</select></label>
    <div className="small muted">{cur[2]}{mode === 'multi' && multiOk && st.ai.providers && <> Providers: {st.ai.providers.join(', ')}.</>}</div>
    {!multiOk && <div className="tiny muted">Multi-AI needs at least two AI providers with keys. The site owner can add one in Render (see the admin AI Decision Engine page).</div>}</div>
}

export function aiErrorHelp(code: string | undefined, message: string) {
  if (code === 'ai_not_configured') return 'AI is not switched on for this website yet. The site owner must add an AI key (AI_API_KEY) in Render. Until then you can still enter answers by hand.'
  if (code === 'ai_paper_quota_exceeded' || code === 'ai_quota_exceeded') return message + ' (daily limit)'
  return message
}

/** The "Generate Answer Key with AI" bar: button + progress + honest summary. */
export function GenerateBar({ paperId, st, active, reload, showLink }: { paperId: string; st: AnswerStatus | null; active: boolean; reload: () => void; showLink?: boolean }) {
  const toast = useToast(); const { user } = useAuth(); const [busy, setBusy] = useState(false); const [test, setTest] = useState<{ ok: boolean; message: string; search?: any } | null>(null)
  const isAdmin = user?.role === 'administrator' || user?.role === 'superuser'
  const check = async () => { setBusy(true); setTest(null); try { setTest(await api<{ ok: boolean; message: string; search?: any }>('/ai/test-connection/', { method: 'POST' })) } catch (e) { setTest({ ok: false, message: errMsg(e) }) } finally { setBusy(false) } }
  const go = async (body: Record<string, unknown> = {}) => {
    setBusy(true)
    try { await api(`/ai/papers/${paperId}/generate-answers/`, { body: { ...body, ...(getMode() ? { mode: getMode() } : {}) } }); toast('AI is generating the answer key…', 'ok'); await reload() }
    catch (e: any) { toast(aiErrorHelp(e?.code, errMsg(e)), 'err') } finally { setBusy(false) }
  }
  if (!st) return null
  const s = st.summary, job = st.job
  return <div className="card stack-sm">
    <div className="row spread"><b><Sparkles size={16} style={{ verticalAlign: '-3px' }} /> Answer key</b>
      <span className="small muted">{s.with_answer} of {s.total} questions have an answer</span></div>
    {!st.ai.configured && st.ai.library_ready && <Alert kind="info">The AI is not set up on this server, so only questions that appear in your reference library (with a printed answer) can be answered automatically. Others stay unanswered; you can type those by hand.</Alert>}
    {!st.ai.configured && !st.ai.library_ready && <Alert kind="warn">AI answer generation is not set up on this server yet (the owner must add <code>AI_API_KEY</code> in Render). You can still type answers by hand and create tests.</Alert>}
    {active && job && <><Bar value={job.progress_percent} /><div className="row spread"><div className="small muted">AI is researching and answering: {job.processed} of {job.total} questions done. This page updates by itself.</div>
      <Btn className="sm" variant="danger" onClick={async () => { try { await api(`/ai/jobs/${job.id}/cancel/`, { method: 'POST' }); toast('Generation cancelled. Finished answers were kept.', 'ok'); await reload() } catch (e) { toast(errMsg(e), 'err') } }}>Cancel</Btn></div></>}
    {!active && job?.status === 'cancelled' && <Alert kind="warn">Generation was cancelled. Press “Retry missing / failed” to resume where it stopped.</Alert>}
    {!active && job?.status === 'failed' && <Alert kind="err">{job.error || 'Answer generation failed.'}</Alert>}
    {!active && job?.status === 'completed' && job.error && <Alert kind="warn">{job.error}{job.failed_batches > 0 && ' Press “Retry missing / failed” to finish the rest.'}</Alert>}
    {!active && s.with_answer > 0 && <div className="small muted">Whole paper: {s.ai_suggested > 0 && <>{s.ai_suggested} AI-suggested (not verified) · </>}{s.source_supported > 0 && <>{s.source_supported} verified with reliable sources · </>}{(s.calculated ?? 0) > 0 && <>{s.calculated} verified by calculation · </>}{(s.failed ?? 0) > 0 && <>{s.failed} generation failed · </>}
      {(s.ai_agreement ?? 0) > 0 && <>{s.ai_agreement} AI agreement – not independently verified · </>}{(s.ai_disagreement ?? 0) > 0 && <>{s.ai_disagreement} AI disagreement – manual review required · </>}{s.verified_or_corrected > 0 && <>{s.verified_or_corrected} verified/corrected · </>}{(s.conflicting ?? 0) > 0 && <>{s.conflicting} conflicting sources · </>}{(s.unreadable ?? 0) > 0 && <>{s.unreadable} unreadable · </>}{s.needs_manual > 0 && <>{s.needs_manual} insufficient evidence · </>}{s.no_answer > 0 && <>{s.no_answer} pending generation</>}</div>}
    {!active && st.ai.configured && <ModePicker st={st} />}
    {!active && job?.decision_stats && job.mode === 'multi' && <div className="small muted">Last Multi-AI run: {job.decision_stats.agreed ?? 0} questions where the AIs agreed · {job.decision_stats.disagreed ?? 0} where they disagreed ({job.decision_stats.settled_by_sources ?? 0} settled by sources, {job.decision_stats.unsettled ?? 0} left for you to check){Object.entries(job.decision_stats.providers ?? {}).filter(([, v]) => v.error).map(([n, v]) => <div key={n} style={{ color: 'var(--warn)' }}>{n}: {v.error}</div>)}</div>}
    <div className="row" style={{ flexWrap: 'wrap' }}>
      <Btn variant="primary" busy={busy || active} disabled={(!st.ai.configured && !st.ai.library_ready) || active} onClick={() => go(s.with_answer > 0 ? { only_missing: true } : {})}><Sparkles size={16} />Generate Answer Key with AI</Btn>
      {isAdmin && <Btn busy={busy} onClick={check}>Test AI connection</Btn>}
      {showLink && <Link className="btn" to={`/app/papers/${paperId}/answers`}><ListChecks size={16} />View &amp; edit answer key</Link>}
    </div>
    {test && <Alert kind={test.ok ? 'ok' : 'err'}>{test.message}</Alert>}
    {(test as any)?.google_search && <Alert kind={(test as any).google_search.available ? 'ok' : 'info'}>{(test as any).google_search.message}</Alert>}
    {test?.search?.wikipedia?.enabled && <Alert kind={test.search.wikipedia.ok ? 'ok' : 'err'}>{test.search.wikipedia.message}</Alert>}
    {!active && job?.search_message && job.search_status !== 'off' && <Alert kind={job.search_status === 'ok' ? 'ok' : job.search_status === 'failed' ? 'err' : 'warn'}>{job.search_message}</Alert>}
    {st.ai.configured && <div className="small muted">{st.ai.internet_research
      ? `Uses ${st.ai.provider}. Before answering, EXAMAI searches online (${(st.ai.search?.sources ?? []).join(', ')}) and shows a source link only when the answer is backed by a page it really found.`
      : `Uses ${st.ai.provider} without internet search, so answers are marked “AI suggestion – unverified”.`} Always check answers marked uncertain.</div>}
  </div>
}
