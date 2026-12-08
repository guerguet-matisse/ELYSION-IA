import { useState, type FormEvent } from 'react'
import { Badge, Button, Card, ErrorBanner, PageTitle, Spinner, inputCls } from '../components/ui'
import { DocViewer } from '../components/DocViewer'
import { api } from '../services/api'
import type { SearchHit, SearchResponse } from '../types'

export function Search() {
  const [q, setQ] = useState('')
  const [res, setRes] = useState<SearchResponse | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [viewer, setViewer] = useState<SearchHit | null>(null)

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (q.trim().length < 2) return
    setBusy(true); setErr(null)
    try { setRes(await api.search(q.trim())) } catch (x) { setErr((x as Error).message); setRes(null) } finally { setBusy(false) }
  }
  return (
    <div className="mx-auto max-w-3xl p-6">
      <PageTitle title="Recherche" hint="Recherche hybride (mots-clés + sens) dans les documents auxquels vous avez accès." />
      <form onSubmit={submit} className="mb-4 flex gap-2">
        <input aria-label="Recherche" className={inputCls} value={q} onChange={(e) => setQ(e.target.value)} placeholder="ex. contrat Dupont 2025" />
        <Button type="submit" disabled={busy}>Rechercher</Button>
      </form>
      <ErrorBanner message={err} />
      {busy && <Spinner label="Recherche…" />}
      {res?.degraded && <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-700 dark:bg-amber-950 dark:text-amber-300">Recherche sémantique indisponible : résultats par mots-clés uniquement.</p>}
      {res && !res.hits.length && !busy && <p className="text-sm text-zinc-500">Aucun document pertinent.</p>}
      <div className="space-y-3">
        {res?.hits.map((h) => (
          <Card key={`${h.document_id}-${h.position}`} className="cursor-pointer transition hover:border-indigo-400">
            <div role="button" tabIndex={0} onClick={() => setViewer(h)} onKeyDown={(e) => e.key === 'Enter' && setViewer(h)}>
              <div className="flex items-center gap-2"><span className="font-medium">{h.title}</span>{h.cos !== null && <Badge>sens {h.cos.toFixed(2)}</Badge>}{h.lex !== null && <Badge tone="ok">mots-clés</Badge>}</div>
              <div className="mt-0.5 truncate font-mono text-xs text-zinc-500">{h.path}</div>
              <p className="mt-2 line-clamp-3 text-sm text-zinc-600 dark:text-zinc-400">{h.excerpt}</p>
            </div>
          </Card>
        ))}
      </div>
      {viewer && <DocViewer documentId={viewer.document_id} title={viewer.title} path={viewer.path} highlight={viewer.position} onClose={() => setViewer(null)} />}
    </div>
  )
}
