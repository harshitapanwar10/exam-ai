import { DragEvent, FormEvent, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { FileUp, X } from 'lucide-react'
import { api, ApiError, Page } from '../../lib/api'
import { Examination, Paper, Subject } from '../../lib/types'
import { bytes, errMsg } from '../../lib/util'
import { Alert, Btn, Field, PageHeader, useAsync } from '../../components/ui'

const MAX = 25 * 1024 * 1024
const OK = ['application/pdf', 'image/jpeg', 'image/png']

export default function Upload() {
  const nav = useNavigate(); const input = useRef<HTMLInputElement>(null)
  const [files, setFiles] = useState<File[]>([]); const [title, setTitle] = useState(''); const [exam, setExam] = useState(''); const [subject, setSubject] = useState('')
  const [auto, setAuto] = useState(true); const [enc, setEnc] = useState('auto'); const [year, setYear] = useState(''); const [prev, setPrev] = useState(false); const [busy, setBusy] = useState(false); const [err, setErr] = useState(''); const [drag, setDrag] = useState(false)
  const exams = useAsync(() => api<Page<Examination>>('/examinations/', { query: { page_size: 100 } }))
  const subjects = useAsync(() => exam ? api<Page<Subject>>('/subjects/', { query: { examination: exam, page_size: 100 } }) : Promise.resolve(null), [exam])

  const add = (list: FileList | File[]) => {
    const next = [...files]; const problems: string[] = []
    for (const f of Array.from(list)) {
      if (!OK.includes(f.type) && !/\.(pdf|jpe?g|png)$/i.test(f.name)) problems.push(`${f.name}: only PDF, JPG or PNG files are accepted.`)
      else if (f.size > MAX) problems.push(`${f.name}: larger than 25 MB.`)
      else next.push(f)
    }
    setFiles(next); setErr(problems.join(' '))
    if (!title && next[0]) setTitle(next[0].name.replace(/\.[^.]+$/, ''))
  }
  const drop = (e: DragEvent) => { e.preventDefault(); setDrag(false); add(e.dataTransfer.files) }
  const submit = async (e: FormEvent) => {
    e.preventDefault(); if (!files.length) return setErr('Choose at least one file.')
    setBusy(true); setErr('')
    const fd = new FormData(); files.forEach(f => fd.append('files', f)); fd.append('title', title.trim())
    if (exam) fd.append('examination', exam); if (subject) fd.append('subject', subject); if (year) fd.append('exam_year', year); fd.append('is_previous_year', String(prev)); fd.append('auto_answer_key', String(auto)); fd.append('text_encoding', enc)
    try { const p = await api<Paper>('/papers/', { form: fd }); nav(`/app/papers/${p.id}`) }
    catch (x) {
      if (x instanceof ApiError && x.code === 'duplicate_paper') { setErr(x.message + ' Upload again with a different title if this is intentional.') } else setErr(errMsg(x) + (x instanceof ApiError && x.status === 400 ? ' ' + Object.values(x.fieldErrors()).join(' ') : ''))
    } finally { setBusy(false) }
  }
  return <div className="stack" style={{ maxWidth: 720 }}>
    <PageHeader title="Upload question paper" sub="PDF, scanned PDF, or photos (JPG/PNG). Hindi and English are both supported." />
    <form className="card stack" onSubmit={submit}>
      <div onDragOver={e => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)} onDrop={drop} onClick={() => input.current?.click()} role="button" tabIndex={0}
        onKeyDown={e => e.key === 'Enter' && input.current?.click()}
        style={{ border: `2px dashed ${drag ? 'var(--sky-500)' : 'var(--sky-300)'}`, background: drag ? 'var(--sky-100)' : 'var(--sky-50)', borderRadius: 18, padding: '2rem 1rem', textAlign: 'center', cursor: 'pointer', transition: '.15s' }}>
        <FileUp size={34} color="var(--sky-500)" /><div><b>Tap to choose files</b> or drag them here</div><div className="small muted">PDF, JPG, PNG · up to 25 MB each · multiple photos allowed</div>
        <input ref={input} data-testid="file-input" type="file" multiple hidden accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" onChange={e => { if (e.target.files) add(e.target.files); e.target.value = '' }} /></div>
      {files.length > 0 && <div className="stack-sm">{files.map((f, i) => <div key={i} className="row spread card flat" style={{ padding: '.5rem .8rem' }}><span className="grow" style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>{f.name}</span><span className="small muted">{bytes(f.size)}</span>
        <button type="button" className="btn ghost sm" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((_, j) => j !== i))}><X size={16} /></button></div>)}</div>}
      <Field label="Paper title" value={title} onChange={e => setTitle(e.target.value)} placeholder="e.g. REET Level 2 – 2024" required maxLength={200} />
      <div className="grid g2">
        <label className="field"><span>Examination</span><select className="input" value={exam} onChange={e => { setExam(e.target.value); setSubject('') }}><option value="">Not specified</option>{exams.data?.results.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
        <label className="field"><span>Subject</span><select className="input" value={subject} onChange={e => setSubject(e.target.value)} disabled={!exam}><option value="">Not specified</option>{subjects.data?.results.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
        <Field label="Exam year" type="number" min={1950} max={2100} value={year} onChange={e => setYear(e.target.value)} />
        <label className="row" style={{ alignSelf: 'end', minHeight: 44 }}><input type="checkbox" checked={prev} onChange={e => setPrev(e.target.checked)} /> This is a previous-year paper</label></div>
      <label className="field"><span>Hindi text in the PDF</span><select className="input" value={enc} onChange={e => setEnc(e.target.value)}>
        <option value="auto">Detect automatically (recommended)</option><option value="unicode">Normal Hindi / English (Unicode)</option><option value="krutidev">Kruti Dev 010 (old Hindi font)</option></select></label>
      <label className="row" style={{ minHeight: 44 }}><input type="checkbox" checked={auto} onChange={e => setAuto(e.target.checked)} /> Generate the answer key automatically with AI after extraction</label>
      {err && <Alert kind="err">{err}</Alert>}
      <Btn variant="primary" busy={busy} type="submit" className="block">Upload and extract questions</Btn>
      <p className="small muted" style={{ margin: 0 }}>Your files are private. Extraction runs in the background; you can start a test as soon as it finishes.</p>
    </form></div>
}
