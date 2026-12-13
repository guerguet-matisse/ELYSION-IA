import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Badge, ErrorBanner, Icon, Logo } from '../components/ui'
import { DocViewer } from '../components/DocViewer'
import { SqlViewer } from '../components/SqlViewer'
import { LocalViewer } from '../components/LocalViewer'
import { RichText } from '../components/RichText'
import { useAuth } from '../hooks/useAuth'
import { api } from '../services/api'
import type { ChatFile, Conversation, Message, Source } from '../types'

type Mode = 'auto' | 'docs' | 'data' | 'general'
const MODES: { id: Mode; label: string; hint: string }[] = [
  { id: 'auto', label: 'Auto', hint: 'Vos documents d’abord, sinon culture générale (signalée)' },
  { id: 'docs', label: 'Documents', hint: 'Uniquement vos documents, toujours sourcé' },
  { id: 'data', label: 'Données', hint: 'Chiffres calculés dans vos bases SQL : requête vérifiée, en lecture seule' },
  { id: 'general', label: 'Général', hint: 'Assistant généraliste, sans documents' },
]
const SUGGESTIONS = [
  { t: 'Retrouver un document', q: 'Retrouve la procédure de maintenance des machines' },
  { t: 'Résumer un sujet', q: 'Résume les informations sur le projet en cours' },
  { t: 'Trouver une facture', q: 'Dans quel dossier se trouve la facture de septembre ?' },
  { t: 'Question générale', q: 'Rédige un e-mail de relance poli pour un devis' },
]
const GENERAL_PREFIX = 'ℹ️ '
const ACCEPT = '.pdf,.docx,.xlsx,.pptx,.txt,.csv,.png,.jpg,.jpeg,.tif,.tiff,.bmp'
const kb = (n: number) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} Ko` : `${(n / 1024 / 1024).toFixed(1)} Mo`)

function Sources({ sources, onOpen }: { sources: Source[]; onOpen: (s: Source) => void }) {
  return (
    <div className="mt-3 grid gap-1.5 sm:grid-cols-2">
      {sources.map((s) => (
        <button key={s.n} onClick={() => onOpen(s)} className="group flex items-start gap-2 rounded-xl border border-zinc-200/80 bg-zinc-50/60 p-2.5 text-left text-xs transition hover:border-violet-300 hover:bg-white dark:border-white/10 dark:bg-white/[.03] dark:hover:border-violet-500/40">
          <span className={`mt-px flex size-5 shrink-0 items-center justify-center rounded-md text-[11px] font-semibold ${s.cited ? 'bg-violet-100 text-violet-700 dark:bg-violet-500/20 dark:text-violet-200' : 'bg-zinc-200/70 text-zinc-500 dark:bg-white/10'}`}>{s.n}</span>
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-1.5"><span className="truncate font-medium text-zinc-800 dark:text-zinc-100">{s.title}</span>{!s.cited && <span className="shrink-0 text-[10px] text-amber-600 dark:text-amber-400">non cité</span>}</span>
            <span className="mt-0.5 block truncate font-mono text-[10.5px] text-zinc-400">{s.path}</span>
          </span>
        </button>
      ))}
    </div>
  )
}

function Feedback({ cid, m }: { cid: string; m: Message }) {
  const [rating, setRating] = useState<number | null>(m.feedback ?? null)
  const [asking, setAsking] = useState(false)
  const [comment, setComment] = useState('')
  const [sent, setSent] = useState(false)
  const send = (r: -1 | 0 | 1, c = '') => api.feedback(cid, m.id, r, c).then(() => setRating(r || null)).catch(() => undefined)
  const vote = (r: -1 | 1) => {
    const next = rating === r ? 0 : r
    setSent(false); setAsking(next === -1); setComment('')
    void send(next)
  }
  const btn = (r: -1 | 1, label: string) => (
    <button aria-label={label} aria-pressed={rating === r} onClick={() => vote(r)}
      className={`rounded-md p-1 transition ${rating === r ? (r > 0 ? 'text-emerald-600' : 'text-amber-600') : 'text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700 dark:hover:bg-white/5'}`}>
      <Icon name={r > 0 ? 'up' : 'down'} className="size-3.5" /></button>)
  return (<>
    {btn(1, 'Réponse utile')}{btn(-1, 'Réponse à améliorer')}
    {sent && <span className="text-[11px] text-zinc-400">Merci pour votre retour</span>}
    {asking && (
      <form className="mt-2 flex w-full flex-col gap-2" onSubmit={(e) => { e.preventDefault(); void send(-1, comment.trim()).then(() => { setAsking(false); setSent(true) }) }}>
        <label className="text-xs text-zinc-500" htmlFor={`fb-${m.id}`}>Qu’est-ce qui n’allait pas ? (facultatif — visible par l’administrateur, sans votre question ni la réponse)</label>
        <textarea id={`fb-${m.id}`} maxLength={500} rows={2} value={comment} onChange={(e) => setComment(e.target.value)}
          className="w-full resize-none rounded-lg border border-zinc-200 bg-white p-2 text-sm dark:border-white/10 dark:bg-zinc-900" placeholder="Ex. : montant erroné, mauvaise source…" />
        <div className="flex gap-2">
          <button type="submit" className="rounded-md bg-zinc-900 px-2.5 py-1 text-xs font-medium text-white dark:bg-white dark:text-zinc-900">Envoyer</button>
          <button type="button" onClick={() => setAsking(false)} className="rounded-md px-2.5 py-1 text-xs text-zinc-500 hover:bg-zinc-100 dark:hover:bg-white/5">Ignorer</button>
        </div>
      </form>)}
  </>)
}

function Assistant({ m, cid, onOpen }: { m: Message; cid?: string; onOpen: (s: Source) => void }) {
  const [copied, setCopied] = useState(false)
  const general = m.content.startsWith(GENERAL_PREFIX)
  const body = general ? m.content.split('\n\n').slice(1).join('\n\n') : m.content
  const cite = (n: number) => { const s = m.sources.find((x) => x.n === n); if (s) onOpen(s) }
  return (
    <div className="fade-in flex gap-3">
      <div className="mt-0.5 shrink-0"><Logo size={26} /></div>
      <div className="min-w-0 flex-1 text-[14.5px] text-zinc-800 dark:text-zinc-200">
        {general && <div className="mb-2"><Badge tone="warn">Culture générale · aucun document de l’entreprise</Badge></div>}
        <RichText text={body} onCite={m.sources?.length ? cite : undefined} />
        {m.sources?.length > 0 && <Sources sources={m.sources} onOpen={onOpen} />}
        <div className="mt-2 flex flex-wrap items-center gap-1">
          <button onClick={() => { void navigator.clipboard?.writeText(body); setCopied(true); setTimeout(() => setCopied(false), 1200) }}
            className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700 dark:hover:bg-white/5"><Icon name="copy" className="size-3.5" />{copied ? 'Copié' : 'Copier'}</button>
          {cid && m.id !== 'live' && <Feedback cid={cid} m={m} />}
        </div>
      </div>
    </div>
  )
}

export function Chat() {
  const { user } = useAuth()
  const [convs, setConvs] = useState<Conversation[]>([])
  const [current, setCurrent] = useState<string | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [text, setText] = useState('')
  const [mode, setMode] = useState<Mode>(() => (localStorage.getItem('elysion_mode') as Mode) || 'auto')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [viewer, setViewer] = useState<Source | null>(null)
  const [files, setFiles] = useState<ChatFile[]>([])
  const [uploading, setUploading] = useState<string[]>([])
  const [drag, setDrag] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const bottom = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)

  const refresh = useCallback(() => api.conversations().then(setConvs).catch((e) => setErr(e.message)), [])
  useEffect(() => { refresh() }, [refresh])
  useEffect(() => { bottom.current?.scrollIntoView?.({ behavior: 'smooth' }) }, [messages, busy])
  useEffect(() => { try { localStorage.setItem('elysion_mode', mode) } catch { /* stockage indisponible */ } }, [mode])
  const [pcOnline, setPcOnline] = useState(0)
  const [usePc, setUsePc] = useState(() => { try { return localStorage.getItem('elysion_pc') !== 'off' } catch { return true } })
  useEffect(() => {
    const check = () => api.deviceStatus().then((r) => setPcOnline(r.online)).catch(() => setPcOnline(0))
    check(); const t = setInterval(check, 30000); return () => clearInterval(t)
  }, [])
  useEffect(() => { try { localStorage.setItem('elysion_pc', usePc ? 'on' : 'off') } catch { /* stockage indisponible */ } }, [usePc])
  useEffect(() => { const t = input.current; if (t) { t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight, 200) + 'px' } }, [text])

  async function open(id: string) {
    setCurrent(id); setErr(null)
    try { const [m, f] = await Promise.all([api.messages(id), api.files(id)]); setMessages(m); setFiles(f) } catch (e) { setErr((e as Error).message) }
  }
  function fresh() { setCurrent(null); setMessages([]); setFiles([]); setErr(null); input.current?.focus() }

  async function attach(list: FileList | File[] | null) {
    const arr = Array.from(list ?? [])
    if (!arr.length) return
    setErr(null)
    let id = current
    try {
      if (!id) { id = (await api.createConversation()).id; setCurrent(id); refresh() }
    } catch (e) { setErr((e as Error).message); return }
    for (const f of arr) {
      if (f.size > 10 * 1024 * 1024) { setErr(`« ${f.name} » dépasse 10 Mo`); continue }
      setUploading((u) => [...u, f.name])
      try { const r = await api.uploadFile(id, f); setFiles((x) => [...x, r]) }
      catch (e) { setErr(`« ${f.name} » : ${(e as Error).message}`) }
      finally { setUploading((u) => u.filter((n) => n !== f.name)) }
    }
  }
  async function detach(fid: string) {
    if (!current) return
    try { await api.deleteFile(current, fid); setFiles((x) => x.filter((f) => f.id !== fid)) } catch (e) { setErr((e as Error).message) }
  }
  async function remove(id: string) {
    try { await api.deleteConversation(id); if (id === current) fresh(); refresh() } catch (e) { setErr((e as Error).message) }
  }

  async function send(q?: string) {
    const content = (q ?? text).trim()
    if (!content || busy) return
    setBusy(true); setErr(null)
    const temp: Message = { id: 'tmp-' + Date.now(), role: 'user', content, sources: [], created_at: new Date().toISOString() }
    setMessages((m) => [...m, temp]); setText('')
    try {
      let id = current
      if (!id) { id = (await api.createConversation()).id; setCurrent(id) }
      const live: Message = { id: 'live', role: 'assistant', content: '', sources: [], created_at: new Date().toISOString() }
      let started = false
      const answer = await api.sendStream(id, content, mode !== 'general', mode === 'auto', (t) => {
        if (!started) { started = true; setMessages((m) => [...m, live]) }
        live.content += t
        setMessages((m) => m.map((x) => (x.id === 'live' ? { ...live } : x)))
      }, mode === 'data' ? 'only' : mode === 'general' ? 'off' : 'auto', usePc)
      setMessages((m) => [...m.filter((x) => x.id !== 'live'), answer])  // version finale : citations nettoyées, sources
      refresh()
    } catch (e) {
      setMessages((m) => m.filter((x) => x.id !== temp.id && x.id !== 'live'))  // rien n'est enregistré côté serveur
      setText(content); setErr((e as Error).message)
    } finally { setBusy(false) }
  }
  const onKey = (e: KeyboardEvent) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }
  const first = (user?.full_name && user.full_name !== 'Administrateur' ? user.full_name.split(' ')[0] : '')

  return (
    <div className="flex h-full">
      <div className="flex w-64 shrink-0 flex-col border-r border-zinc-200/80 dark:border-white/10">
        <div className="p-3">
          <button onClick={fresh} className="flex w-full items-center gap-2 rounded-lg border border-zinc-200/80 bg-white px-3 py-2 text-[13px] font-medium shadow-sm transition hover:bg-zinc-50 dark:border-white/10 dark:bg-white/5 dark:hover:bg-white/10">
            <Icon name="plus" />Nouvelle conversation</button>
        </div>
        <div className="px-4 pb-1 text-[11px] font-medium uppercase tracking-wider text-zinc-400">Historique</div>
        <ul className="flex-1 space-y-0.5 overflow-y-auto px-2 pb-3">
          {convs.map((c) => (
            <li key={c.id} className={`group flex items-center rounded-lg ${c.id === current ? 'bg-zinc-100 dark:bg-white/10' : 'hover:bg-zinc-50 dark:hover:bg-white/5'}`}>
              <button className="min-w-0 flex-1 truncate px-3 py-2 text-left text-[13px] text-zinc-700 dark:text-zinc-300" onClick={() => open(c.id)}>{c.title}</button>
              <button aria-label={`Supprimer ${c.title}`} className="mr-1 rounded p-1 text-zinc-400 opacity-0 hover:text-red-500 group-hover:opacity-100" onClick={() => remove(c.id)}><Icon name="trash" className="size-3.5" /></button>
            </li>
          ))}
          {!convs.length && <li className="px-3 py-2 text-[13px] text-zinc-400">Aucune conversation</li>}
        </ul>
      </div>

      <div className="relative flex min-w-0 flex-1 flex-col">
        <div className="flex-1 overflow-y-auto">
          {!messages.length ? (
            <div className="ely-glow flex min-h-full flex-col items-center justify-center px-6 py-12">
              <div className="fade-in w-full max-w-2xl text-center">
                <div className="mb-5 flex justify-center"><Logo size={48} /></div>
                <h1 className="text-[26px] font-semibold tracking-tight">Bonjour{first ? ` ${first}` : ''}, je suis ELYSION.</h1>
                <p className="mx-auto mt-2 max-w-lg text-[15px] text-zinc-500">Votre assistant IA privé : je retrouve, résume et explique les informations de vos documents et e-mails, en citant mes sources. Je peux aussi vous aider sur des questions générales.</p>
                <div className="mt-8 grid gap-2 text-left sm:grid-cols-2">
                  {SUGGESTIONS.map((s) => (
                    <button key={s.t} onClick={() => send(s.q)} className="rounded-xl border border-zinc-200/80 bg-white/80 p-3.5 text-left shadow-[0_1px_2px_rgba(0,0,0,.04)] transition hover:-translate-y-px hover:border-violet-300 hover:shadow-md dark:border-white/10 dark:bg-white/[.03] dark:hover:border-violet-500/40">
                      <div className="text-[13px] font-medium">{s.t}</div><div className="mt-0.5 text-[12.5px] text-zinc-500">{s.q}</div>
                    </button>))}
                </div>
              </div>
            </div>
          ) : (
            <div className="mx-auto max-w-3xl space-y-7 px-6 py-8">
              {messages.map((m) => m.role === 'user' ? (
                <div key={m.id} className="fade-in flex justify-end"><div className="max-w-[80%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-zinc-900 px-4 py-2.5 text-[14.5px] text-white dark:bg-white dark:text-zinc-900">{m.content}</div></div>
              ) : <Assistant key={m.id} m={m} cid={current ?? undefined} onOpen={setViewer} />)}
              {busy && !messages.some((x) => x.id === 'live') && (
                <div className="flex items-center gap-3"><Logo size={26} /><span className="flex items-center gap-1 text-sm text-zinc-400" aria-label="ELYSION réfléchit…">
                  <span className="dot size-1.5 rounded-full bg-violet-500" /><span className="dot size-1.5 rounded-full bg-violet-500" /><span className="dot size-1.5 rounded-full bg-violet-500" /></span></div>
              )}
              <div ref={bottom} />
            </div>
          )}
        </div>

        <div className="px-6 pb-5 pt-2">
          <div className="mx-auto max-w-3xl">
            <ErrorBanner message={err} />
            <div onDragOver={(e) => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)} onDrop={(e) => { e.preventDefault(); setDrag(false); attach(e.dataTransfer.files) }}
              className={`mt-2 rounded-2xl border bg-white p-2 shadow-[0_8px_30px_rgba(0,0,0,.06)] transition focus-within:border-violet-300 focus-within:ring-4 focus-within:ring-violet-500/10 dark:bg-zinc-900 ${drag ? 'border-violet-400 ring-4 ring-violet-500/15' : 'border-zinc-200/90 dark:border-white/10'}`}>
              {(files.length > 0 || uploading.length > 0) && (
                <div className="flex flex-wrap gap-1.5 px-1.5 pb-1.5 pt-1" aria-label="Fichiers joints">
                  {files.map((f) => (
                    <span key={f.id} className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-zinc-50 py-1 pl-2 pr-1 text-xs dark:border-white/10 dark:bg-white/5">
                      <Icon name="doc" className="size-3.5 text-violet-500" /><span className="max-w-[180px] truncate font-medium">{f.filename}</span>
                      <span className="text-zinc-400">{kb(f.size)}{f.ocr ? ' · OCR' : ''}</span>
                      <button aria-label={`Retirer ${f.filename}`} onClick={() => detach(f.id)} className="rounded p-0.5 text-zinc-400 hover:bg-zinc-200 hover:text-zinc-700 dark:hover:bg-white/10"><Icon name="x" className="size-3" /></button>
                    </span>))}
                  {uploading.map((n) => (
                    <span key={n} className="inline-flex items-center gap-1.5 rounded-lg border border-dashed border-violet-300 py-1 pl-2 pr-2 text-xs text-zinc-500">
                      <span className="size-3 animate-spin rounded-full border-2 border-zinc-300 border-t-violet-600" />{n} · lecture…</span>))}
                </div>)}
              <textarea ref={input} aria-label="Message" rows={1} className="block max-h-[200px] w-full resize-none bg-transparent px-2.5 py-2 text-[14.5px] outline-none placeholder:text-zinc-400"
                placeholder={files.length ? 'Posez une question sur vos fichiers…' : 'Posez votre question… (ou glissez un fichier ici)'} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey} maxLength={8000} />
              <div className="flex items-center justify-between gap-2 px-1">
                <div className="flex items-center gap-1.5">
                <input ref={picker} type="file" multiple accept={ACCEPT} className="hidden" aria-label="Joindre un fichier" onChange={(e) => { attach(e.target.files); e.target.value = '' }} />
                <button onClick={() => picker.current?.click()} title="Joindre un fichier (PDF, Word, Excel, image… 10 Mo max.)" aria-label="Joindre un fichier"
                  className="flex size-8 items-center justify-center rounded-lg text-zinc-500 transition hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-white/10 dark:hover:text-white"><Icon name="clip" /></button>
                {pcOnline > 0 && mode !== 'general' && mode !== 'data' && (
                  <button aria-pressed={usePc} onClick={() => setUsePc(!usePc)} title={usePc ? 'Cherche aussi dans vos fichiers personnels (sur votre PC, non conservés)' : 'Vos fichiers personnels ne sont pas consultés'}
                    className={`flex h-8 items-center gap-1 rounded-lg px-2 text-xs font-medium transition ${usePc ? 'bg-violet-100 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300' : 'text-zinc-400 hover:bg-zinc-100 dark:hover:bg-white/10'}`}>
                    <Icon name="pc" className="size-4" />Mon PC</button>)}
                <div role="radiogroup" aria-label="Mode de réponse" className="flex rounded-lg bg-zinc-100 p-0.5 dark:bg-white/5">
                  {MODES.map((x) => (
                    <button key={x.id} role="radio" aria-checked={mode === x.id} title={x.hint} onClick={() => setMode(x.id)}
                      className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${mode === x.id ? 'bg-white text-zinc-900 shadow-sm dark:bg-white/15 dark:text-white' : 'text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200'}`}>{x.label}</button>))}
                </div>
                </div>
                <button onClick={() => send()} disabled={busy || !text.trim()} aria-label="Envoyer"
                  className="flex size-8 items-center justify-center rounded-lg bg-zinc-900 text-white transition hover:bg-zinc-700 disabled:opacity-30 dark:bg-white dark:text-zinc-900"><Icon name="send" /></button>
              </div>
            </div>
            <p className="mt-2 text-center text-[11px] text-zinc-400">{files.length ? 'Vos fichiers joints sont lus en priorité, et ne sont visibles que dans cette conversation' : MODES.find((x) => x.id === mode)!.hint} · Entrée pour envoyer, Maj+Entrée pour un saut de ligne</p>
          </div>
        </div>
      </div>
      {viewer?.kind === 'sql' && <SqlViewer s={viewer} onClose={() => setViewer(null)} />}
      {viewer?.kind === 'local' && <LocalViewer s={viewer} onClose={() => setViewer(null)} />}
      {viewer && !viewer.kind && <DocViewer documentId={viewer.document_id} title={viewer.title} path={viewer.path} highlight={viewer.position} onClose={() => setViewer(null)} />}
    </div>
  )
}
