import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Badge, Button, Card, ErrorBanner, PageTitle, Spinner, inputCls } from '../components/ui'
import { api } from '../services/api'
import type { AiStatus, DataSource, Job } from '../types'

function AiCard({ s }: { s: AiStatus }) {
  const o = s.ollama
  return (
    <Card>
      <h2 className="mb-3 font-medium">Moteur IA</h2>
      <div className="flex flex-wrap gap-2 text-sm">
        <Badge tone={o.reachable ? 'ok' : 'err'}>Ollama {o.reachable ? 'connecté' : 'injoignable'}</Badge>
        {o.reachable && <Badge tone={o.chat_model_available ? 'ok' : 'err'}>chat : {o.chat_model}{o.chat_model_available ? '' : ' (absent)'}</Badge>}
        {o.reachable && <Badge tone={o.embed_model_available ? 'ok' : 'warn'}>embeddings : {o.embed_model}{o.embed_model_available ? '' : ' (absent → ollama pull)'}</Badge>}
        <Badge>mode {s.deployment_mode}</Badge>
        <Badge>contexte {s.context_tokens} tokens</Badge>
        <Badge tone={s.allow_external_ai ? 'warn' : 'ok'}>{s.allow_external_ai ? 'IA externe autorisée' : 'aucune donnée vers l’extérieur'}</Badge>
      </div>
    </Card>
  )
}

export function Admin() {
  const [ai, setAi] = useState<AiStatus | null>(null)
  const [sources, setSources] = useState<DataSource[]>([])
  const [jobs, setJobs] = useState<Job[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [indexing, setIndexing] = useState<string | null>(null)
  const [f, setF] = useState({ name: '', root: '', acl: 'role:admin', ext: false })

  const load = useCallback(async () => {
    try {
      const [a, s, j] = await Promise.all([api.aiStatus(), api.sources(), api.jobs()])
      setAi(a); setSources(s); setJobs(j)
    } catch (e) { setErr((e as Error).message) }
  }, [])
  useEffect(() => { load() }, [load])

  async function create(e: FormEvent) {
    e.preventDefault(); setErr(null)
    try {
      await api.createSource({ name: f.name.trim(), root: f.root.trim(), acl: f.acl.split(',').map((x) => x.trim()).filter(Boolean), allow_external: f.ext })
      setF({ name: '', root: '', acl: 'role:admin', ext: false }); load()
    } catch (x) { setErr((x as Error).message) }
  }
  async function run(id: string) {
    setIndexing(id); setErr(null)
    try { await api.indexSource(id) } catch (x) { setErr((x as Error).message) } finally { setIndexing(null); load() }
  }
  return (
    <div className="mx-auto max-w-4xl space-y-5 p-6">
      <PageTitle title="Administration" />
      <ErrorBanner message={err} />
      {ai && <AiCard s={ai} />}
      <Card>
        <h2 className="mb-3 font-medium">Sources documentaires</h2>
        <ul className="mb-4 space-y-2">
          {sources.map((s) => (
            <li key={s.id} className="flex items-center justify-between gap-3 rounded-lg border border-zinc-200 p-3 text-sm dark:border-zinc-800">
              <div className="min-w-0"><div className="font-medium">{s.name}</div><div className="truncate font-mono text-xs text-zinc-500">{s.config.root}</div>
                <div className="mt-1 flex flex-wrap gap-1">{s.config.acl.map((a) => <Badge key={a}>{a}</Badge>)}{s.config.allow_external && <Badge tone="warn">envoi externe autorisé</Badge>}</div></div>
              <Button variant="ghost" disabled={indexing === s.id} onClick={() => run(s.id)}>{indexing === s.id ? <Spinner label="Indexation…" /> : 'Indexer'}</Button>
            </li>
          ))}
          {!sources.length && <li className="text-sm text-zinc-500">Aucune source.</li>}
        </ul>
        <form onSubmit={create} className="grid gap-2 sm:grid-cols-2">
          <input aria-label="Nom de la source" className={inputCls} placeholder="Nom (ex. Partage Compta)" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required />
          <input aria-label="Dossier" className={inputCls} placeholder="Dossier (ex. C:/Donnees/Compta)" value={f.root} onChange={(e) => setF({ ...f, root: e.target.value })} required />
          <input aria-label="ACL" className={inputCls + ' sm:col-span-2'} placeholder="Accès : role:admin, role:compta, user:<id>, tenant:*" value={f.acl} onChange={(e) => setF({ ...f, acl: e.target.value })} />
          <label className="flex items-center gap-2 text-xs text-zinc-500 sm:col-span-2"><input type="checkbox" checked={f.ext} onChange={(e) => setF({ ...f, ext: e.target.checked })} />Autoriser l’envoi des extraits à un fournisseur IA externe</label>
          <Button type="submit" className="sm:col-span-2">Ajouter la source</Button>
        </form>
      </Card>
      <Card>
        <h2 className="mb-3 font-medium">Dernières indexations</h2>
        <ul className="space-y-2 text-sm">
          {jobs.slice(0, 8).map((j) => (
            <li key={j.id} className="rounded-lg border border-zinc-200 p-3 dark:border-zinc-800">
              <div className="flex items-center gap-2"><Badge tone={j.status === 'done' ? 'ok' : j.status === 'failed' ? 'err' : 'warn'}>{j.status}</Badge><span className="text-xs text-zinc-500">{j.finished_at ? new Date(j.finished_at).toLocaleString('fr-FR') : '…'}</span></div>
              {Object.keys(j.stats).length > 0 && <div className="mt-1 text-xs text-zinc-500">{Object.entries(j.stats).map(([k, v]) => `${k}: ${v}`).join(' · ')}</div>}
              {j.error && <div className="mt-1 text-xs text-red-600 dark:text-red-400">{j.error}</div>}
            </li>
          ))}
          {!jobs.length && <li className="text-zinc-500">Aucune indexation.</li>}
        </ul>
      </Card>
    </div>
  )
}
