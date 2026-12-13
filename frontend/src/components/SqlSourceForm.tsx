import { useEffect, useState, type FormEvent } from 'react'
import { api } from '../services/api'
import type { DataSource, SqlConn, SqlDialect, SqlTableConf, SqlTableIn, SqlTableInfo } from '../types'
import { Badge, Button, ErrorBanner, Spinner, inputCls } from './ui'

const PORTS: Record<SqlDialect, number> = { mssql: 1433, mysql: 3306, postgresql: 5432 }
const LABELS: Record<SqlDialect, string> = { mssql: 'SQL Server', mysql: 'MySQL / MariaDB', postgresql: 'PostgreSQL' }
const SENSITIVE = /(iban|bic|password|passwd|mot_?de_?passe|mdp|secret|token|salaire|salary|nir|secu|carte|card|cvv)/i
const C0: SqlConn = { dialect: 'mssql', host: '', port: null, database: '', username: '', password: '', ssl: false }
const list = (v: string) => v.split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean)
type Pick = SqlTableIn & { on: boolean; aclText: string }

function initial(t: SqlTableInfo, conf?: SqlTableConf): Pick {
  const short = t.name.split('.').pop() ?? t.name
  if (conf) return { ...conf, description: conf.description ?? '', on: true, aclText: conf.acl.join(', ') }
  return { name: t.name, label: short.charAt(0).toUpperCase() + short.slice(1), description: '', on: false, aclText: 'role:admin',
    columns: t.columns.map((c) => c.name).filter((c) => !SENSITIVE.test(c)), key: t.key,
    title_column: t.columns.find((c) => /^(nom|name|libelle|libellé|titre|title|raison_sociale|designation)$/i.test(c.name))?.name ?? null,
    acl: ['role:admin'], index: !!t.key, analytics: true }
}

/** Ajout (sans `source`) ou modification des tables d'une base SQL existante (avec `source`). */
export function SqlSourceForm({ source, onDone }: { source?: DataSource; onDone: () => void }) {
  const [c, setC] = useState<SqlConn>(C0)
  const [name, setName] = useState('')
  const [maxRows, setMaxRows] = useState(20000)
  const [ext, setExt] = useState(false)
  const [found, setFound] = useState<SqlTableInfo[] | null>(null)
  const [picks, setPicks] = useState<Record<string, Pick>>({})
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => {
    if (!source) return
    setBusy(true)
    api.sqlTables(source.id).then((r) => {
      const conf = Object.fromEntries(r.configured.map((t) => [t.name.toLowerCase(), t]))
      setFound(r.tables)
      setPicks(Object.fromEntries(r.tables.map((t) => [t.name, initial(t, conf[t.name.toLowerCase()])])))
    }).catch((e) => setErr((e as Error).message)).finally(() => setBusy(false))
  }, [source])

  async function test(e: FormEvent) {
    e.preventDefault(); setErr(null); setBusy(true)
    try {
      const r = await api.sqlTest(c)
      setFound(r.tables); setPicks(Object.fromEntries(r.tables.map((t) => [t.name, initial(t)])))
    } catch (x) { setErr((x as Error).message); setFound(null) } finally { setBusy(false) }
  }
  const set = (n: string, p: Partial<Pick>) => setPicks((s) => ({ ...s, [n]: { ...s[n], ...p } }))
  const chosen = Object.values(picks).filter((p) => p.on)

  async function save() {
    setErr(null); setBusy(true)
    const tables: SqlTableIn[] = chosen.map(({ on: _on, aclText, ...p }) => ({ ...p, acl: list(aclText) }))
    try {
      if (source) await api.setSqlTables(source.id, tables)
      else await api.createSqlSource({ ...c, name: name.trim(), tables, max_rows: maxRows, allow_external: ext })
      setC(C0); setFound(null); setPicks({}); setName(''); onDone()
    } catch (x) { setErr((x as Error).message) } finally { setBusy(false) }
  }

  return (
    <div className="space-y-3">
      <ErrorBanner message={err} />
      {!source && (
        <form onSubmit={test} className="grid gap-2 sm:grid-cols-3" aria-label="Connexion à la base SQL">
          <select aria-label="Moteur" className={inputCls} value={c.dialect} onChange={(e) => setC({ ...c, dialect: e.target.value as SqlDialect })}>
            {(Object.keys(LABELS) as SqlDialect[]).map((d) => <option key={d} value={d}>{LABELS[d]}</option>)}</select>
          <input aria-label="Serveur" className={inputCls} placeholder="Serveur (ex. srv-erp ou 192.168.1.20)" value={c.host} onChange={(e) => setC({ ...c, host: e.target.value })} required />
          <input aria-label="Port" type="number" min={1} max={65535} className={inputCls} placeholder={`Port (${PORTS[c.dialect]})`} value={c.port ?? ''} onChange={(e) => setC({ ...c, port: e.target.value ? Number(e.target.value) : null })} />
          <input aria-label="Base" className={inputCls} placeholder="Nom de la base" value={c.database} onChange={(e) => setC({ ...c, database: e.target.value })} required />
          <input aria-label="Utilisateur SQL" className={inputCls} placeholder="Utilisateur (lecture seule)" value={c.username} onChange={(e) => setC({ ...c, username: e.target.value })} required autoComplete="off" />
          <input aria-label="Mot de passe SQL" type="password" className={inputCls} placeholder="Mot de passe" value={c.password} onChange={(e) => setC({ ...c, password: e.target.value })} required autoComplete="new-password" />
          <label className="flex items-center gap-2 text-xs text-zinc-500"><input type="checkbox" checked={c.ssl} onChange={(e) => setC({ ...c, ssl: e.target.checked })} />Connexion chiffrée (TLS)</label>
          <Button type="submit" variant="ghost" className="sm:col-span-2" disabled={busy}>{busy && !found ? <Spinner label="Connexion…" /> : 'Tester la connexion et lister les tables'}</Button>
        </form>)}
      {busy && source && !found && <Spinner label="Lecture des tables…" />}
      {found && (
        <div className="space-y-2">
          <p className="text-xs text-zinc-500">{found.length} table(s) ou vue(s) trouvée(s). Cochez celles qu’ELYSION peut lire ; les colonnes sensibles (IBAN, mots de passe, salaires…) sont décochées d’office.</p>
          <ul className="max-h-[32rem] space-y-2 overflow-y-auto pr-1" aria-label="Tables de la base">
            {found.map((t) => {
              const p = picks[t.name]
              return (
                <li key={t.name} className={`rounded-lg border p-3 text-sm ${p?.on ? 'border-violet-300 bg-violet-50/40 dark:border-violet-500/40 dark:bg-violet-500/5' : 'border-zinc-200 dark:border-zinc-800'}`}>
                  <label className="flex items-center gap-2 font-medium"><input type="checkbox" aria-label={`Utiliser ${t.name}`} checked={!!p?.on} onChange={(e) => set(t.name, { on: e.target.checked })} />
                    <span className="font-mono">{t.name}</span><span className="text-xs font-normal text-zinc-500">{t.columns.length} colonnes</span></label>
                  {p?.on && (
                    <div className="mt-3 grid gap-2 sm:grid-cols-2">
                      <input aria-label={`Libellé ${t.name}`} className={inputCls} placeholder="Libellé (ex. Factures clients)" value={p.label} onChange={(e) => set(t.name, { label: e.target.value })} />
                      <input aria-label={`Accès ${t.name}`} className={inputCls} placeholder="Accès : role:compta, role:admin ou tenant:*" value={p.aclText} onChange={(e) => set(t.name, { aclText: e.target.value })} />
                      <input aria-label={`Description ${t.name}`} className={inputCls + ' sm:col-span-2'} placeholder="Description pour l’IA (ex. une ligne par facture émise, montant en euros HT)" value={p.description} onChange={(e) => set(t.name, { description: e.target.value })} />
                      <select aria-label={`Identifiant ${t.name}`} className={inputCls} value={p.key ?? ''} onChange={(e) => set(t.name, { key: e.target.value || null })}>
                        <option value="">Identifiant : aucun</option>{t.columns.map((x) => <option key={x.name} value={x.name}>Identifiant : {x.name}</option>)}</select>
                      <select aria-label={`Titre ${t.name}`} className={inputCls} value={p.title_column ?? ''} onChange={(e) => set(t.name, { title_column: e.target.value || null })}>
                        <option value="">Titre des fiches : identifiant</option>{p.columns.map((x) => <option key={x} value={x}>Titre : {x}</option>)}</select>
                      <div className="flex flex-wrap gap-x-3 gap-y-1 sm:col-span-2" aria-label={`Colonnes ${t.name}`}>
                        {t.columns.map((x) => (
                          <label key={x.name} className="flex items-center gap-1 text-xs"><input type="checkbox" checked={p.columns.includes(x.name)}
                            onChange={(e) => set(t.name, { columns: e.target.checked ? [...p.columns, x.name] : p.columns.filter((y) => y !== x.name) })} />
                            <span className={SENSITIVE.test(x.name) ? 'text-amber-600 dark:text-amber-400' : ''}>{x.name}</span><span className="text-zinc-400">{x.type.toLowerCase()}</span></label>))}
                      </div>
                      <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={p.index} onChange={(e) => set(t.name, { index: e.target.checked })} />Fiches consultables (recherche, citations)</label>
                      <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={p.analytics} onChange={(e) => set(t.name, { analytics: e.target.checked })} />Questions chiffrées (totaux, moyennes, classements)</label>
                    </div>)}
                </li>)
            })}
          </ul>
          {!source && (
            <div className="grid gap-2 sm:grid-cols-3">
              <input aria-label="Nom de la source SQL" className={inputCls} placeholder="Nom (ex. ERP Sage)" value={name} onChange={(e) => setName(e.target.value)} required />
              <label className="flex items-center gap-2 text-xs text-zinc-500"><span className="shrink-0">Fiches max. par table</span>
                <input aria-label="Lignes maximum par table" type="number" min={1} max={200000} className={inputCls} value={maxRows} onChange={(e) => setMaxRows(Number(e.target.value))} /></label>
              <label className="flex items-center gap-2 text-xs text-zinc-500"><input type="checkbox" checked={ext} onChange={(e) => setExt(e.target.checked)} />Autoriser un fournisseur IA externe</label>
            </div>)}
          <div className="flex flex-wrap items-center gap-2">
            <Button onClick={save} disabled={busy || !chosen.length || (!source && !name.trim())}>{busy ? <Spinner label="Enregistrement…" /> : source ? 'Enregistrer les tables' : `Ajouter la base (${chosen.length} table${chosen.length > 1 ? 's' : ''})`}</Button>
            {chosen.map((p) => <Badge key={p.name}>{p.label}</Badge>)}
          </div>
        </div>)}
    </div>
  )
}
