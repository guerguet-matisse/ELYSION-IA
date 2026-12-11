import { useEffect, useState } from 'react'
import { Badge, Card, ErrorBanner, PageTitle, Spinner } from '../components/ui'
import { DocViewer } from '../components/DocViewer'
import { api } from '../services/api'
import type { DocumentItem } from '../types'

const state = (s: string) => (s === 'indexed' ? <Badge tone="ok">indexé</Badge> : s === 'error' ? <Badge tone="err">erreur</Badge> : <Badge tone="warn">{s}</Badge>)

export function Documents() {
  const [docs, setDocs] = useState<DocumentItem[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [viewer, setViewer] = useState<DocumentItem | null>(null)
  useEffect(() => { api.documents().then(setDocs).catch((e) => setErr(e.message)) }, [])
  return (
    <div className="mx-auto max-w-4xl p-6">
      <PageTitle title="Documents" hint="Documents indexés auxquels vous avez accès." />
      <ErrorBanner message={err} />
      {!docs && !err && <Spinner label="Chargement…" />}
      {docs && !docs.length && <p className="text-sm text-zinc-500">Aucun document accessible.</p>}
      {!!docs?.length && (
        <Card className="overflow-x-auto p-0">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-zinc-200 text-xs uppercase text-zinc-500 dark:border-zinc-800"><tr><th className="px-4 py-2">Document</th><th className="px-4 py-2">Chemin</th><th className="px-4 py-2">État</th></tr></thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.id} className="border-b border-zinc-100 last:border-0 dark:border-zinc-800">
                  <td className="px-4 py-2">{d.meta.kind?.startsWith('email') && <Badge>{d.meta.kind === 'email' ? 'e-mail' : 'pièce jointe'}</Badge>} {d.index_state === 'indexed' ? <button className="font-medium text-indigo-600 hover:underline dark:text-indigo-400" onClick={() => setViewer(d)}>{d.title}</button> : d.title}</td>
                  <td className="px-4 py-2 font-mono text-xs text-zinc-500">{d.path}</td>
                  <td className="px-4 py-2">{state(d.index_state)}{d.meta.error && <span className="ml-2 text-xs text-red-600 dark:text-red-400">{d.meta.error}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {viewer && <DocViewer documentId={viewer.id} title={viewer.title} path={viewer.path} onClose={() => setViewer(null)} />}
    </div>
  )
}
