import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Badge, ErrorBanner, Icon, Logo } from '../components/ui'
import { DocViewer } from '../components/DocViewer'
import { RichText } from '../components/RichText'
import { useAuth } from '../hooks/useAuth'
import { api } from '../services/api'
import type { Conversation, Message, Source } from '../types'

type Mode = 'auto' | 'docs' | 'general'
const MODES: { id: Mode; label: string; hint: string }[] = [
  { id: 'auto', label: 'Auto', hint: 'Vos documents d’abord, sinon culture générale (signalée)' },
  { id: 'docs', label: 'Documents', hint: 'Uniquement vos documents, toujours sourcé' },
  { id: 'general', label: 'Général', hint: 'Assistant généraliste, sans documents' },
]
const SUGGESTIONS = [
  { t: 'Retrouver un document', q: 'Retrouve la procédure de maintenance des machines' },
  { t: 'Résumer un sujet', q: 'Résume les informations sur le projet en cours' },
  { t: 'Trouver une facture', q: 'Dans quel dossier se trouve la facture de septembre ?' },
  { t: 'Question générale', q: 'Rédige un e-mail de relance poli pour un devis' },
]
const GENERAL_PREFIX = 'ℹ️ '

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

function Assistant({ m, onOpen }: { m: Message; onOpen: (s: Source) => void }) {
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
        <button onClick={() => { void navigator.clipboard?.writeText(body); setCopied(true); setTimeout(() => setCopied(false), 1200) }}
          className="mt-2 inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700 dark:hover:bg-white/5"><Icon name="copy" className="size-3.5" />{copied ? 'Copié' : 'Copier'}</button>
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
  const bottom = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)

  const refresh = useCallback(() => api.conversations().then(setConvs).catch((e) => setErr(e.message)), [])
  useEffect(() => { refresh() }, [refresh])
  useEffect(() => { bottom.current?.scrollIntoView?.({ behavior: 'smooth' }) }, [messages, busy])
  useEffect(() => { try { localStorage.setItem('elysion_mode', mode) } catch { /* stockage indisponible */ } }, [mode])
  useEffect(() => { const t = input.current; if (t) { t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight, 200) + 'px' } }, [text])

  async function open(id: string) {
    setCurrent(id); setErr(null)
    try { setMessages(await api.messages(id)) } catch (e) { setErr((e as Error).message) }
  }
  function fresh() { setCurrent(null); setMessages([]); setErr(null); input.current?.focus() }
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
      })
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
              ) : <Assistant key={m.id} m={m} onOpen={setViewer} />)}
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
            <div className="mt-2 rounded-2xl border border-zinc-200/90 bg-white p-2 shadow-[0_8px_30px_rgba(0,0,0,.06)] transition focus-within:border-violet-300 focus-within:ring-4 focus-within:ring-violet-500/10 dark:border-white/10 dark:bg-zinc-900">
              <textarea ref={input} aria-label="Message" rows={1} className="block max-h-[200px] w-full resize-none bg-transparent px-2.5 py-2 text-[14.5px] outline-none placeholder:text-zinc-400"
                placeholder="Posez votre question…" value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey} maxLength={8000} />
              <div className="flex items-center justify-between gap-2 px-1">
                <div role="radiogroup" aria-label="Mode de réponse" className="flex rounded-lg bg-zinc-100 p-0.5 dark:bg-white/5">
                  {MODES.map((x) => (
                    <button key={x.id} role="radio" aria-checked={mode === x.id} title={x.hint} onClick={() => setMode(x.id)}
                      className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${mode === x.id ? 'bg-white text-zinc-900 shadow-sm dark:bg-white/15 dark:text-white' : 'text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200'}`}>{x.label}</button>))}
                </div>
                <button onClick={() => send()} disabled={busy || !text.trim()} aria-label="Envoyer"
                  className="flex size-8 items-center justify-center rounded-lg bg-zinc-900 text-white transition hover:bg-zinc-700 disabled:opacity-30 dark:bg-white dark:text-zinc-900"><Icon name="send" /></button>
              </div>
            </div>
            <p className="mt-2 text-center text-[11px] text-zinc-400">{MODES.find((x) => x.id === mode)!.hint} · Entrée pour envoyer, Maj+Entrée pour un saut de ligne</p>
          </div>
        </div>
      </div>
      {viewer && <DocViewer documentId={viewer.document_id} title={viewer.title} path={viewer.path} highlight={viewer.position} onClose={() => setViewer(null)} />}
    </div>
  )
}
