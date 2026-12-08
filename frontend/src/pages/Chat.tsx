import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Badge, Button, ErrorBanner, Spinner, inputCls } from '../components/ui'
import { DocViewer } from '../components/DocViewer'
import { api } from '../services/api'
import type { Conversation, Message, Source } from '../types'

function SourceList({ sources, onOpen }: { sources: Source[]; onOpen: (s: Source) => void }) {
  return (
    <div className="mt-3 space-y-1.5 border-t border-zinc-200 pt-2 dark:border-zinc-800">
      <div className="text-xs font-medium uppercase tracking-wide text-zinc-500">Sources</div>
      {sources.map((s) => (
        <button key={s.n} onClick={() => onOpen(s)} className="block w-full rounded-lg border border-zinc-200 p-2 text-left text-xs transition hover:border-indigo-400 dark:border-zinc-800">
          <div className="flex items-center gap-2">
            <Badge tone={s.cited ? 'ok' : 'warn'}>[{s.n}]</Badge>
            <span className="truncate font-medium">{s.title}</span>
            {!s.cited && <span className="text-amber-600 dark:text-amber-400">non cité</span>}
          </div>
          <div className="mt-1 truncate font-mono text-zinc-500">{s.path}</div>
          <div className="mt-1 line-clamp-2 text-zinc-600 dark:text-zinc-400">{s.excerpt}</div>
        </button>
      ))}
    </div>
  )
}

export function Chat() {
  const [convs, setConvs] = useState<Conversation[]>([])
  const [current, setCurrent] = useState<string | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [text, setText] = useState('')
  const [useDocs, setUseDocs] = useState(true)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [viewer, setViewer] = useState<Source | null>(null)
  const bottom = useRef<HTMLDivElement>(null)

  const refresh = useCallback(() => api.conversations().then(setConvs).catch((e) => setErr(e.message)), [])
  useEffect(() => { refresh() }, [refresh])
  useEffect(() => { bottom.current?.scrollIntoView?.({ behavior: 'smooth' }) }, [messages, busy])

  async function open(id: string) {
    setCurrent(id); setErr(null)
    try { setMessages(await api.messages(id)) } catch (e) { setErr((e as Error).message) }
  }
  function fresh() { setCurrent(null); setMessages([]); setErr(null) }
  async function remove(id: string) {
    try { await api.deleteConversation(id); if (id === current) fresh(); refresh() } catch (e) { setErr((e as Error).message) }
  }

  async function send() {
    const content = text.trim()
    if (!content || busy) return
    setBusy(true); setErr(null)
    const temp: Message = { id: 'tmp-' + Date.now(), role: 'user', content, sources: [], created_at: new Date().toISOString() }
    setMessages((m) => [...m, temp]); setText('')
    try {
      let id = current
      if (!id) { id = (await api.createConversation()).id; setCurrent(id) }
      const answer = await api.send(id, content, useDocs)
      setMessages((m) => [...m, answer])
      refresh()
    } catch (e) {
      setMessages((m) => m.filter((x) => x.id !== temp.id))  // non enregistré côté serveur
      setText(content); setErr((e as Error).message)
    } finally { setBusy(false) }
  }
  const onKey = (e: KeyboardEvent) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }

  return (
    <div className="flex h-full">
      <div className="flex w-64 shrink-0 flex-col border-r border-zinc-200 dark:border-zinc-800">
        <div className="p-3"><Button className="w-full" onClick={fresh}>＋ Nouvelle conversation</Button></div>
        <ul className="flex-1 space-y-0.5 overflow-y-auto px-2 pb-3">
          {convs.map((c) => (
            <li key={c.id} className={`group flex items-center rounded-lg ${c.id === current ? 'bg-zinc-100 dark:bg-zinc-800' : 'hover:bg-zinc-50 dark:hover:bg-zinc-900'}`}>
              <button className="min-w-0 flex-1 truncate px-3 py-2 text-left text-sm" onClick={() => open(c.id)}>{c.title}</button>
              <button aria-label={`Supprimer ${c.title}`} className="px-2 text-zinc-400 opacity-0 hover:text-red-500 group-hover:opacity-100" onClick={() => remove(c.id)}>✕</button>
            </li>
          ))}
          {!convs.length && <li className="px-3 py-2 text-sm text-zinc-500">Aucune conversation</li>}
        </ul>
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex-1 space-y-4 overflow-y-auto p-6">
          {!messages.length && <p className="mt-16 text-center text-zinc-500">Posez une question sur vos documents.<br /><span className="text-sm">Les réponses citent leurs sources.</span></p>}
          {messages.map((m) => (
            <div key={m.id} className={`fade-in flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
              <div className={`max-w-[75%] rounded-2xl px-4 py-2.5 text-sm ${m.role === 'user' ? 'bg-indigo-600 text-white' : 'border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900'}`}>
                <div className="whitespace-pre-wrap">{m.content}</div>
                {m.sources?.length > 0 && <SourceList sources={m.sources} onOpen={setViewer} />}
              </div>
            </div>
          ))}
          {busy && <div className="pl-2"><Spinner label="ELYSION réfléchit…" /></div>}
          <div ref={bottom} />
        </div>
        <div className="space-y-2 border-t border-zinc-200 p-4 dark:border-zinc-800">
          <ErrorBanner message={err} />
          <div className="flex gap-2">
            <textarea aria-label="Message" rows={2} className={inputCls + ' resize-none'} placeholder="Votre question… (Entrée pour envoyer, Maj+Entrée pour un saut de ligne)" value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey} maxLength={8000} />
            <Button onClick={send} disabled={busy || !text.trim()}>Envoyer</Button>
          </div>
          <label className="flex items-center gap-2 text-xs text-zinc-500"><input type="checkbox" checked={useDocs} onChange={(e) => setUseDocs(e.target.checked)} />Répondre à partir de mes documents</label>
        </div>
      </div>
      {viewer && <DocViewer documentId={viewer.document_id} title={viewer.title} path={viewer.path} highlight={viewer.position} onClose={() => setViewer(null)} />}
    </div>
  )
}
