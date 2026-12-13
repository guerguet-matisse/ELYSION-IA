import { useEffect, useState } from 'react'
import { Badge, Button, Card, ErrorBanner, PageTitle, Spinner } from '../components/ui'
import { CompareModal } from '../components/CompareModal'
import { DocViewer } from '../components/DocViewer'
import { api } from '../services/api'
import type { DocumentItem } from '../types'

const state = (s: string) => (s === 'indexed' ? <Badge tone="ok">indexé</Badge> : s === 'error' ? <Badge tone="err">erreur</Badge> : <Badge tone="warn">{s}</Badge>)

export function Documents() {
  const [docs, setDocs] = useState<DocumentItem[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [viewer, setViewer] = useState<DocumentItem | null>(null)
  const [sel, setSel] = useState<string[]>([])
  const [cmp, setCmp] = useState<[string, string] | null>(null)
  useEffect(() => { api.documents().then(setDocs).catch((e) => setErr(e.message)) }, [])
  const toggle = (id: string) => setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s.slice(-1), id]))  // 2 au maximum
  return (
    <div className="mx-auto max-w-5xl p-6">
      <div className="flex items-start justify-between gap-4">
        <PageTitle title="Documents" hint="Documents indexés auxquels vous avez accès. Cochez-en deux pour les comparer." />
        <Button variant="ghost" disabled={sel.length !== 2} onClick={() => setCmp([sel[0], sel[1]])}>Comparer ({sel.length}/2)</Button>
      </div>
      <ErrorBanner message={err} />
      {!docs && !err && <Spinner label="Chargement…" />}
      {docs && !docs.length && <p className="text-sm text-zinc-500">Aucun document accessible.</p>}
      {!!docs?.length && (
        <Card className="overflow-x-auto p-0">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-zinc-200 text-xs uppercase text-zinc-500 dark:border-white/10"><tr><th className="w-8 px-3 py-2" /><th className="px-4 py-2">Document</th><th className="px-4 py-2">Chemin</th><th className="px-4 py-2">État</th></tr></thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.id} className={`border-b border-zinc-100 last:border-0 dark:border-white/5 ${sel.includes(d.id) ? 'bg-violet-50/60 dark:bg-violet-500/10' : ''}`}>
                  <td className="px-3 py-2"><input type="checkbox" aria-label={`Sélectionner ${d.title}`} disabled={d.index_state !== 'indexed'} checked={sel.includes(d.id)} onChange={() => toggle(d.id)} /></td>
                  <td className="px-4 py-2">{d.meta.kind?.startsWith('email') && <Badge>{d.meta.kind === 'email' ? 'e-mail' : 'pièce jointe'}</Badge>} {d.index_state === 'indexed' ? <button className="font-medium text-violet-700 hover:underline dark:text-violet-300" onClick={() => setViewer(d)}>{d.title}</button> : d.title}</td>
                  <td className="px-4 py-2 font-mono text-xs text-zinc-500">{d.path}</td>
                  <td className="px-4 py-2">{state(d.index_state)}{d.meta.error && <span className="ml-2 text-xs text-red-600 dark:text-red-400">{d.meta.error}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {viewer && <DocViewer documentId={viewer.id} title={viewer.title} path={viewer.path} onClose={() => setViewer(null)} />}
      {cmp && <CompareModal a={cmp[0]} b={cmp[1]} onClose={() => setCmp(null)} />}
    </div>
  )
}
