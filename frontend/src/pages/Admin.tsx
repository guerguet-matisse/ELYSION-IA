import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Badge, Button, Card, ErrorBanner, PageTitle, Spinner, inputCls } from '../components/ui'
import { api } from '../services/api'
import type { AiStatus, DataSource, Health, Job } from '../types'
import { SqlSourceForm } from '../components/SqlSourceForm'
import { AdminDevicesCard } from '../components/DevicesCard'

const M0 = { name: '', azure_tenant_id: '', client_id: '', client_secret: '', mailboxes: '', days: 90, extra_acl: '', allow_external: false }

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

const LEVEL = { ok: ['ok', 'OK'], warn: ['warn', 'Attention'], off: ['warn', 'Non configuré'], error: ['err', 'Problème'] } as const

export function HealthCard({ h }: { h: Health }) {
  return (
    <Card>
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="font-medium">Santé du système</h2>
        <Badge tone={LEVEL[h.status][0]}>{h.status === 'ok' ? 'Tout fonctionne' : h.status === 'warn' ? 'À surveiller' : 'Action requise'}</Badge>
      </div>
      <ul className="divide-y divide-zinc-100 text-sm dark:divide-white/5" aria-label="Contrôles de santé">
        {h.checks.map((c) => (
          <li key={c.id} className="flex items-start justify-between gap-3 py-2">
            <div><p className="font-medium">{c.label}</p><p className="text-zinc-500">{c.detail}</p></div>
            <Badge tone={LEVEL[c.level][0]}>{LEVEL[c.level][1]}</Badge>
          </li>))}
      </ul>
      {h.backup?.last_file && <p className="mt-2 text-xs text-zinc-400">Dernier fichier : {h.backup.last_file} · sauvegarde quotidienne à {h.backup.schedule} · copiez le dossier « backups » hors du serveur.</p>}
    </Card>
  )
}

export function Admin() {
  const [health, setHealth] = useState<Health | null>(null)
  const [ai, setAi] = useState<AiStatus | null>(null)
  const [sources, setSources] = useState<DataSource[]>([])
  const [jobs, setJobs] = useState<Job[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [indexing, setIndexing] = useState<string | null>(null)
  const [f, setF] = useState({ name: '', root: '', acl: 'role:admin', ext: false })
  const [m, setM] = useState(M0)
  const [secretFor, setSecretFor] = useState<{ id: string; value: string } | null>(null)
  const [confirmDel, setConfirmDel] = useState<string | null>(null)
  const [editSql, setEditSql] = useState<string | null>(null)

  useEffect(() => { api.health().then(setHealth).catch(() => setHealth(null)) }, [])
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
  async function createM365(e: FormEvent) {
    e.preventDefault(); setErr(null)
    const list = (v: string) => v.split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean)
    try {
      await api.createM365Source({ name: m.name.trim(), azure_tenant_id: m.azure_tenant_id.trim(), client_id: m.client_id.trim(), client_secret: m.client_secret,
        mailboxes: list(m.mailboxes), days: Number(m.days), extra_acl: list(m.extra_acl), allow_external: m.allow_external })
      setM(M0); load()
    } catch (x) { setErr((x as Error).message); setM({ ...m, client_secret: '' }) }  // le secret n'est jamais conservé en cas d'erreur
  }
  async function act(fn: () => Promise<unknown>) { setErr(null); try { await fn() } catch (x) { setErr((x as Error).message) } finally { load() } }
  async function run(id: string) {
    setIndexing(id); setErr(null)
    try { await api.indexSource(id) } catch (x) { setErr((x as Error).message) } finally { setIndexing(null); load() }
  }
  return (
    <div className="mx-auto max-w-4xl space-y-5 p-6">
      <PageTitle title="Administration" />
      <ErrorBanner message={err} />
      {health && <HealthCard h={health} />}
      {ai && <AiCard s={ai} />}
      <Card>
        <h2 className="mb-3 font-medium">Sources documentaires</h2>
        <ul className="mb-4 space-y-2">
          {sources.map((s) => (
            <li key={s.id} className="flex items-center justify-between gap-3 rounded-lg border border-zinc-200 p-3 text-sm dark:border-zinc-800">
              <div className="min-w-0"><div className="font-medium">{s.name}</div><div className="truncate font-mono text-xs text-zinc-500">{s.kind === 'm365' ? `${s.config.mailboxes?.length ?? 0} boîte(s) · ${s.config.days} jours` : s.kind === 'sql' ? `${s.config.host}/${s.config.database} · ${s.config.tables?.length ?? 0} table(s)` : s.config.root}</div>
                <div className="mt-1 flex flex-wrap gap-1">{s.kind === 'm365' && <Badge tone="ok">Microsoft 365</Badge>}{s.kind === 'sql' && <Badge tone="ok">Base SQL</Badge>}
                  {s.kind === 'sql' && s.config.tables?.map((t) => <Badge key={t.alias}>{t.label} : {t.acl.join(', ')}</Badge>)}
                  {(s.kind === 'm365' ? s.config.extra_acl : s.config.acl)?.map((a) => <Badge key={a}>{a}</Badge>)}{s.config.allow_external && <Badge tone="warn">envoi externe autorisé</Badge>}</div>
                {secretFor?.id === s.id && (
                  <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); act(async () => { await api.setSourceSecret(s.id, secretFor.value); setSecretFor(null) }) }}>
                    <input aria-label="Nouveau secret client" type="password" className={inputCls} placeholder={s.kind === 'sql' ? 'Nouveau mot de passe SQL' : 'Nouveau secret client Azure'} value={secretFor.value} onChange={(e) => setSecretFor({ id: s.id, value: e.target.value })} autoComplete="off" /><Button type="submit">OK</Button></form>)}
                {editSql === s.id && <div className="mt-3"><SqlSourceForm source={s} onDone={() => { setEditSql(null); load() }} /></div>}</div>
              <div className="flex shrink-0 flex-wrap justify-end gap-1">
                <Button variant="ghost" disabled={indexing === s.id} onClick={() => run(s.id)}>{indexing === s.id ? <Spinner label="Indexation…" /> : 'Indexer'}</Button>
                {s.kind === 'sql' && <Button variant="ghost" onClick={() => setEditSql(editSql === s.id ? null : s.id)}>Tables</Button>}
                {(s.kind === 'm365' || s.kind === 'sql') && <Button variant="ghost" onClick={() => setSecretFor({ id: s.id, value: '' })}>{s.kind === 'sql' ? 'Mot de passe' : 'Secret'}</Button>}
                {confirmDel === s.id ? <Button variant="danger" onClick={() => { setConfirmDel(null); act(() => api.deleteSource(s.id)) }}>Confirmer la suppression</Button>
                  : <Button variant="danger" onClick={() => setConfirmDel(s.id)}>Supprimer</Button>}
              </div>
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
        <h2 className="mb-1 font-medium">Ajouter une base de données SQL</h2>
        <p className="mb-3 text-xs text-zinc-500">SQL Server, MySQL / MariaDB ou PostgreSQL. Utilisez un compte en <b>lecture seule</b> : ELYSION n’écrit jamais, et chaque requête est vérifiée avant exécution. Le mot de passe est chiffré dans le coffre.</p>
        <SqlSourceForm onDone={load} />
      </Card>
      <Card>
        <h2 className="mb-1 font-medium">Ajouter des boîtes Microsoft 365</h2>
        <p className="mb-3 text-xs text-zinc-500">Lecture seule (Mail.Read). Le secret est chiffré dans le coffre et n’est plus jamais affiché. Voir docs/microsoft365.md.</p>
        <form onSubmit={createM365} className="grid gap-2 sm:grid-cols-2">
          <input aria-label="Nom de la source M365" className={inputCls} placeholder="Nom (ex. Boîtes direction)" value={m.name} onChange={(e) => setM({ ...m, name: e.target.value })} required />
          <input aria-label="Tenant Azure" className={inputCls} placeholder="ID du tenant Azure" value={m.azure_tenant_id} onChange={(e) => setM({ ...m, azure_tenant_id: e.target.value })} required />
          <input aria-label="ID client" className={inputCls} placeholder="ID client (application)" value={m.client_id} onChange={(e) => setM({ ...m, client_id: e.target.value })} required />
          <input aria-label="Secret client" type="password" className={inputCls} placeholder="Secret client" value={m.client_secret} onChange={(e) => setM({ ...m, client_secret: e.target.value })} required autoComplete="off" />
          <textarea aria-label="Boîtes" className={inputCls + ' sm:col-span-2'} rows={2} placeholder="Boîtes (adresses séparées par espace, virgule ou retour à la ligne)" value={m.mailboxes} onChange={(e) => setM({ ...m, mailboxes: e.target.value })} required />
          <input aria-label="Jours à indexer" type="number" min={1} max={3650} className={inputCls} value={m.days} onChange={(e) => setM({ ...m, days: Number(e.target.value) })} />
          <input aria-label="Accès supplémentaires" className={inputCls} placeholder="Accès en plus du propriétaire (ex. role:direction)" value={m.extra_acl} onChange={(e) => setM({ ...m, extra_acl: e.target.value })} />
          <label className="flex items-center gap-2 text-xs text-zinc-500 sm:col-span-2"><input type="checkbox" checked={m.allow_external} onChange={(e) => setM({ ...m, allow_external: e.target.checked })} />Autoriser l’envoi des extraits à un fournisseur IA externe</label>
          <Button type="submit" className="sm:col-span-2">Ajouter les boîtes</Button>
        </form>
      </Card>
      <AdminDevicesCard />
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
