import { useEffect, useState } from 'react'
import { api } from '../services/api'
import type { Comparison } from '../types'
import { Badge, Button, ErrorBanner, Modal, Spinner } from './ui'
import { RichText } from './RichText'

export function CompareModal({ a, b, onClose }: { a: string; b: string; onClose: () => void }) {
  const [res, setRes] = useState<Comparison | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { api.compare(a, b).then(setRes).catch((e) => setErr(e.message)) }, [a, b])
  async function summarize() {
    setBusy(true); setErr(null)
    try { setRes(await api.compare(a, b, true)) } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const style = { add: 'bg-emerald-50 text-emerald-900 dark:bg-emerald-500/10 dark:text-emerald-200', del: 'bg-red-50 text-red-900 line-through decoration-red-300 dark:bg-red-500/10 dark:text-red-200',
    equal: 'text-zinc-600 dark:text-zinc-400', skip: 'text-center text-[11px] italic text-zinc-400' }
  return (
    <Modal title="Comparaison de documents" onClose={onClose}>
      <ErrorBanner message={err} />
      {!res && !err && <Spinner label="Comparaison…" />}
      {res && (
        <div className="space-y-3 text-sm">
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div className="rounded-lg bg-red-50 p-2 dark:bg-red-500/10"><div className="font-medium">A · {res.a.title}</div><div className="truncate font-mono text-zinc-500">{res.a.path}</div></div>
            <div className="rounded-lg bg-emerald-50 p-2 dark:bg-emerald-500/10"><div className="font-medium">B · {res.b.title}</div><div className="truncate font-mono text-zinc-500">{res.b.path}</div></div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge>similarité {Math.round(res.similarity * 100)} %</Badge>
            <Badge tone="ok">+{res.added} ligne(s)</Badge><Badge tone="err">−{res.removed} ligne(s)</Badge>
            {(res.added > 0 || res.removed > 0) && !res.summary && <Button variant="ghost" onClick={summarize} disabled={busy}>{busy ? <Spinner label="Résumé…" /> : 'Résumer les changements'}</Button>}
          </div>
          {res.summary && <div className="rounded-xl border border-violet-200 bg-violet-50/60 p-3 dark:border-violet-500/30 dark:bg-violet-500/10" data-testid="diff-summary"><RichText text={res.summary} /></div>}
          {!res.added && !res.removed && <p className="text-zinc-500">Les deux documents ont un contenu identique.</p>}
          <div className="max-h-[50vh] overflow-y-auto rounded-xl border border-zinc-200/80 font-mono text-[12px] dark:border-white/10">
            {res.blocks.map((b, i) => (
              <div key={i} className={`flex gap-2 px-3 py-0.5 ${style[b.op]}`}>
                {b.op !== 'skip' && <span className="w-3 shrink-0 select-none text-zinc-400">{b.op === 'add' ? '+' : b.op === 'del' ? '−' : ''}</span>}
                <span className="min-w-0 flex-1 whitespace-pre-wrap break-words" data-op={b.op}>{b.op === 'skip' ? `… ${b.text} …` : b.text}</span>
              </div>))}
          </div>
        </div>
      )}
    </Modal>
  )
}
