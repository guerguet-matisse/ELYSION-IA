import { useState, type FormEvent } from 'react'
import { api } from '../services/api'
import { Button, ErrorBanner, inputCls } from './ui'

const list = (v: string) => v.split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean)
const S0 = { name: '', server: '', share: '', path: '', username: '', domain: '', password: '', port: 445, encrypt: true, acl: 'role:admin' }
const E0 = { name: '', url: '', username: '', password: '', auth: 'NTLM' as 'NTLM' | 'basic', access: 'delegate' as 'delegate' | 'impersonation', mailboxes: '', days: 90, extra_acl: '' }

/** Partage réseau Windows / NAS (SMB) : lu directement, sans montage sur le serveur. */
export function SmbForm({ onDone }: { onDone: () => void }) {
  const [f, setF] = useState(S0)
  const [err, setErr] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)
  const conn = () => ({ server: f.server.trim(), share: f.share.trim(), path: f.path.trim(), username: f.username.trim(), domain: f.domain.trim(), password: f.password, port: Number(f.port), encrypt: f.encrypt })
  async function test() {
    setErr(null); setOk(null)
    try { setOk(`Connexion réussie : ${(await api.smbTest(conn())).entries} élément(s) à la racine.`) } catch (x) { setErr((x as Error).message) }
  }
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null); setOk(null)
    try { await api.createSmbSource({ ...conn(), name: f.name.trim(), acl: list(f.acl) }); setF(S0); onDone() }
    catch (x) { setErr((x as Error).message); setF({ ...f, password: '' }) }
  }
  const set = (k: keyof typeof S0) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value })
  return (
    <form onSubmit={submit} className="grid gap-2 sm:grid-cols-2">
      <input aria-label="Nom du partage" className={inputCls} placeholder="Nom (ex. Serveur de fichiers)" value={f.name} onChange={set('name')} required />
      <input aria-label="Serveur SMB" className={inputCls} placeholder="Serveur (ex. srv-fichiers ou 192.168.1.10)" value={f.server} onChange={set('server')} required />
      <input aria-label="Partage" className={inputCls} placeholder="Partage (ex. Commun)" value={f.share} onChange={set('share')} required />
      <input aria-label="Sous-dossier" className={inputCls} placeholder="Sous-dossier (facultatif, ex. Contrats\2026)" value={f.path} onChange={set('path')} />
      <input aria-label="Compte" className={inputCls} placeholder="Compte de service (lecture seule)" value={f.username} onChange={set('username')} autoComplete="off" />
      <input aria-label="Domaine" className={inputCls} placeholder="Domaine (ex. ENTREPRISE)" value={f.domain} onChange={set('domain')} />
      <input aria-label="Mot de passe du partage" type="password" className={inputCls} placeholder="Mot de passe" value={f.password} onChange={set('password')} autoComplete="new-password" />
      <input aria-label="Port" type="number" min={1} max={65535} className={inputCls} value={f.port} onChange={(e) => setF({ ...f, port: Number(e.target.value) })} />
      <input aria-label="Accès au partage" className={inputCls + ' sm:col-span-2'} placeholder="Qui peut interroger ces fichiers : role:compta, user:<id>, tenant:*" value={f.acl} onChange={set('acl')} required />
      <label className="flex items-center gap-2 text-xs text-zinc-500 sm:col-span-2"><input type="checkbox" checked={f.encrypt} onChange={(e) => setF({ ...f, encrypt: e.target.checked })} />Chiffrement SMB 3 (décocher seulement pour un ancien NAS)</label>
      <ErrorBanner message={err} />
      {ok && <p role="status" className="text-sm text-emerald-600 sm:col-span-2 dark:text-emerald-400">{ok}</p>}
      <Button type="button" variant="ghost" onClick={test}>Tester la connexion</Button>
      <Button type="submit">Ajouter le partage</Button>
    </form>
  )
}

/** Exchange Server sur site (EWS) : lecture seule, aucun passage par le cloud. */
export function EwsForm({ onDone }: { onDone: () => void }) {
  const [f, setF] = useState(E0)
  const [err, setErr] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)
  const conn = () => ({ url: f.url.trim(), username: f.username.trim(), password: f.password, auth: f.auth, access: f.access })
  async function test() {
    setErr(null); setOk(null)
    const mb = list(f.mailboxes)[0]
    if (!mb) { setErr('Indiquez au moins une boîte à tester.'); return }
    try { setOk(`Connexion réussie : ${(await api.ewsTest({ ...conn(), mailbox: mb })).inbox_total} message(s) dans la boîte de réception de ${mb}.`) } catch (x) { setErr((x as Error).message) }
  }
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null); setOk(null)
    try { await api.createEwsSource({ ...conn(), name: f.name.trim(), mailboxes: list(f.mailboxes), days: Number(f.days), extra_acl: list(f.extra_acl) }); setF(E0); onDone() }
    catch (x) { setErr((x as Error).message); setF({ ...f, password: '' }) }
  }
  const set = (k: keyof typeof E0) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value })
  return (
    <form onSubmit={submit} className="grid gap-2 sm:grid-cols-2">
      <input aria-label="Nom Exchange" className={inputCls} placeholder="Nom (ex. Exchange siège)" value={f.name} onChange={set('name')} required />
      <input aria-label="Adresse EWS" className={inputCls} placeholder="https://mail.entreprise.local/EWS/Exchange.asmx" value={f.url} onChange={set('url')} required />
      <input aria-label="Compte Exchange" className={inputCls} placeholder="Compte (DOMAINE\svc-elysion)" value={f.username} onChange={set('username')} required autoComplete="off" />
      <input aria-label="Mot de passe Exchange" type="password" className={inputCls} placeholder="Mot de passe" value={f.password} onChange={set('password')} required autoComplete="new-password" />
      <select aria-label="Authentification" className={inputCls} value={f.auth} onChange={(e) => setF({ ...f, auth: e.target.value as 'NTLM' | 'basic' })}><option value="NTLM">NTLM (recommandé)</option><option value="basic">Basic</option></select>
      <select aria-label="Mode d'accès" className={inputCls} value={f.access} onChange={(e) => setF({ ...f, access: e.target.value as 'delegate' | 'impersonation' })}><option value="delegate">Délégation (droits sur chaque boîte)</option><option value="impersonation">Emprunt d’identité (ApplicationImpersonation)</option></select>
      <textarea aria-label="Boîtes Exchange" className={inputCls + ' sm:col-span-2'} rows={2} placeholder="Boîtes (adresses séparées par espace, virgule ou retour à la ligne)" value={f.mailboxes} onChange={set('mailboxes')} required />
      <input aria-label="Jours Exchange" type="number" min={1} max={3650} className={inputCls} value={f.days} onChange={(e) => setF({ ...f, days: Number(e.target.value) })} />
      <input aria-label="Accès supplémentaires Exchange" className={inputCls} placeholder="Accès en plus du propriétaire (ex. role:direction)" value={f.extra_acl} onChange={set('extra_acl')} />
      <ErrorBanner message={err} />
      {ok && <p role="status" className="text-sm text-emerald-600 sm:col-span-2 dark:text-emerald-400">{ok}</p>}
      <Button type="button" variant="ghost" onClick={test}>Tester la connexion</Button>
      <Button type="submit">Ajouter les boîtes Exchange</Button>
    </form>
  )
}
