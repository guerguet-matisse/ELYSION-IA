import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Navigate } from 'react-router-dom'
import { Badge, Button, Card, ErrorBanner, PageTitle, Spinner, inputCls } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { api } from '../services/api'
import type { AdminUser, AuditEntry, RoleItem } from '../types'

export const PERM_LABEL: Record<string, string> = {
  'chat:use': 'Assistant', 'docs:read': 'Documents', 'emails:read': 'E-mails', 'audit:read': 'Journal d’audit', 'admin:users': 'Utilisateurs & rôles',
}

function Checks({ options, value, onChange, label }: { options: string[]; value: string[]; onChange: (v: string[]) => void; label?: (o: string) => string }) {
  const toggle = (o: string) => onChange(value.includes(o) ? value.filter((x) => x !== o) : [...value, o])
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1">
      {options.map((o) => (
        <label key={o} className="flex items-center gap-1.5 text-sm"><input type="checkbox" checked={value.includes(o)} onChange={() => toggle(o)} />{label ? label(o) : o}</label>
      ))}
    </div>
  )
}

function UsersTab() {
  const [users, setUsers] = useState<AdminUser[] | null>(null)
  const [roles, setRoles] = useState<RoleItem[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [f, setF] = useState({ email: '', full_name: '', password: '', roles: [] as string[] })
  const [edit, setEdit] = useState<{ id: string; roles: string[] } | null>(null)
  const [reset, setReset] = useState<{ id: string; password: string } | null>(null)
  const load = useCallback(async () => {
    try { const [u, r] = await Promise.all([api.users(), api.roles()]); setUsers(u); setRoles(r) } catch (e) { setErr((e as Error).message) }
  }, [])
  useEffect(() => { load() }, [load])
  const run = async (fn: () => Promise<unknown>) => { setErr(null); try { await fn(); await load() } catch (e) { setErr((e as Error).message) } }
  const names = roles.map((r) => r.name)

  return (
    <div className="space-y-4">
      <ErrorBanner message={err} />
      {!users && !err && <Spinner label="Chargement…" />}
      {!!users && (
        <Card className="overflow-x-auto p-0">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-zinc-200 text-xs uppercase text-zinc-500 dark:border-zinc-800"><tr><th className="px-4 py-2">Utilisateur</th><th className="px-4 py-2">Rôles</th><th className="px-4 py-2">État</th><th className="px-4 py-2" /></tr></thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className="border-b border-zinc-100 align-top last:border-0 dark:border-zinc-800">
                  <td className="px-4 py-2"><div className="font-medium">{u.email}</div><div className="text-xs text-zinc-500">{u.full_name}</div></td>
                  <td className="px-4 py-2">
                    {edit?.id === u.id ? (
                      <div className="space-y-2"><Checks options={names} value={edit.roles} onChange={(v) => setEdit({ id: u.id, roles: v })} />
                        <div className="flex gap-2"><Button onClick={() => run(async () => { await api.patchUser(u.id, { roles: edit.roles }); setEdit(null) })}>Enregistrer</Button><Button variant="ghost" onClick={() => setEdit(null)}>Annuler</Button></div></div>
                    ) : <div className="flex flex-wrap gap-1">{u.roles.map((r) => <Badge key={r}>{r}</Badge>)}{!u.roles.length && <span className="text-xs text-zinc-400">aucun</span>}</div>}
                  </td>
                  <td className="px-4 py-2"><div className="flex flex-wrap gap-1">
                    <Badge tone={u.is_active ? 'ok' : 'err'}>{u.is_active ? 'actif' : 'désactivé'}</Badge>
                    {u.locked && <Badge tone="warn">verrouillé</Badge>}{u.auth === 'ldap' && <Badge>annuaire</Badge>}{u.auth === 'sso' && <Badge>Microsoft</Badge>}{u.mfa && <Badge tone="ok">2FA</Badge>}</div></td>
                  <td className="px-4 py-2 text-right">
                    <div className="flex flex-wrap justify-end gap-1">
                      {u.auth === 'local' && <Button variant="ghost" onClick={() => setEdit({ id: u.id, roles: u.roles })}>Rôles</Button>}
                      {u.locked && <Button variant="ghost" onClick={() => run(() => api.patchUser(u.id, { unlock: true }))}>Déverrouiller</Button>}
                      {u.auth === 'local' && <Button variant="ghost" onClick={() => setReset({ id: u.id, password: '' })}>Mot de passe</Button>}
                      {u.mfa && <Button variant="ghost" title="Téléphone perdu : l’utilisateur devra reconfigurer la double authentification" onClick={() => run(() => api.resetMfa(u.id))}>Réinit. 2FA</Button>}
                      <Button variant={u.is_active ? 'danger' : 'ghost'} onClick={() => run(() => api.patchUser(u.id, { is_active: !u.is_active }))}>{u.is_active ? 'Désactiver' : 'Réactiver'}</Button>
                    </div>
                    {reset?.id === u.id && (
                      <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); run(async () => { await api.resetPassword(u.id, reset.password); setReset(null) }) }}>
                        <input aria-label="Nouveau mot de passe" type="password" className={inputCls} placeholder="Nouveau mot de passe" value={reset.password} onChange={(e) => setReset({ id: u.id, password: e.target.value })} autoComplete="new-password" />
                        <Button type="submit">OK</Button></form>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      <Card>
        <h2 className="mb-3 font-medium">Nouvel utilisateur</h2>
        <form className="grid gap-2 sm:grid-cols-2" onSubmit={(e: FormEvent) => { e.preventDefault(); run(async () => { await api.createUser(f); setF({ email: '', full_name: '', password: '', roles: [] }) }) }}>
          <input aria-label="E-mail de l’utilisateur" type="email" className={inputCls} placeholder="E-mail" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} required />
          <input aria-label="Nom complet" className={inputCls} placeholder="Nom complet" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} />
          <input aria-label="Mot de passe initial" type="password" className={inputCls + ' sm:col-span-2'} placeholder="Mot de passe initial (10 car. min., lettres + chiffres/symboles)" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} required autoComplete="new-password" />
          <div className="sm:col-span-2">{names.length ? <Checks options={names} value={f.roles} onChange={(v) => setF({ ...f, roles: v })} /> : <p className="text-xs text-zinc-500">Créez d’abord un rôle (onglet Rôles).</p>}</div>
          <Button type="submit" className="sm:col-span-2">Créer l’utilisateur</Button>
        </form>
      </Card>
    </div>
  )
}

function RolesTab() {
  const [roles, setRoles] = useState<RoleItem[] | null>(null)
  const [catalog, setCatalog] = useState<string[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [edit, setEdit] = useState<{ id: string; perms: string[] } | null>(null)
  const [nf, setNf] = useState({ name: '', perms: [] as string[] })
  const load = useCallback(async () => {
    try { const [r, c] = await Promise.all([api.roles(), api.permissionsCatalog()]); setRoles(r); setCatalog(c) } catch (e) { setErr((e as Error).message) }
  }, [])
  useEffect(() => { load() }, [load])
  const run = async (fn: () => Promise<unknown>) => { setErr(null); try { await fn(); await load() } catch (e) { setErr((e as Error).message) } }
  const lbl = (p: string) => PERM_LABEL[p] ?? p
  return (
    <div className="space-y-4">
      <ErrorBanner message={err} />
      {!roles && !err && <Spinner label="Chargement…" />}
      <div className="space-y-2">
        {roles?.map((r) => (
          <Card key={r.id}>
            <div className="flex items-start justify-between gap-3">
              <div><div className="font-medium">{r.name} {r.system && <Badge tone="warn">système</Badge>}</div><div className="mt-0.5 text-xs text-zinc-500">{r.user_count} utilisateur(s)</div></div>
              {!r.system && <div className="flex gap-1"><Button variant="ghost" onClick={() => setEdit({ id: r.id, perms: r.permissions })}>Modifier</Button><Button variant="danger" onClick={() => run(() => api.deleteRole(r.id))}>Supprimer</Button></div>}
            </div>
            {edit?.id === r.id ? (
              <div className="mt-3 space-y-2"><Checks options={catalog} value={edit.perms} onChange={(v) => setEdit({ id: r.id, perms: v })} label={lbl} />
                <div className="flex gap-2"><Button onClick={() => run(async () => { await api.updateRole(r.id, edit.perms); setEdit(null) })}>Enregistrer</Button><Button variant="ghost" onClick={() => setEdit(null)}>Annuler</Button></div></div>
            ) : <div className="mt-2 flex flex-wrap gap-1">{r.system ? <Badge>tous les droits</Badge> : r.permissions.map((p) => <Badge key={p}>{lbl(p)}</Badge>)}</div>}
          </Card>
        ))}
      </div>
      <Card>
        <h2 className="mb-3 font-medium">Nouveau rôle</h2>
        <form className="space-y-2" onSubmit={(e: FormEvent) => { e.preventDefault(); run(async () => { await api.createRole(nf.name.trim(), nf.perms); setNf({ name: '', perms: [] }) }) }}>
          <input aria-label="Nom du rôle" className={inputCls} placeholder="Nom (ex. employe, compta)" value={nf.name} onChange={(e) => setNf({ ...nf, name: e.target.value })} required />
          <Checks options={catalog} value={nf.perms} onChange={(v) => setNf({ ...nf, perms: v })} label={lbl} />
          <div className="flex gap-2"><Button type="submit">Créer le rôle</Button>
            <Button type="button" variant="ghost" onClick={() => setNf({ name: 'employe', perms: ['chat:use', 'docs:read'] })}>Préréglage « employé »</Button></div>
        </form>
      </Card>
    </div>
  )
}

function AuditTab() {
  const [rows, setRows] = useState<AuditEntry[] | null>(null)
  const [action, setAction] = useState('')
  const [more, setMore] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const load = useCallback(async (offset = 0) => {
    try {
      const r = await api.audit({ action: action.trim() || undefined, limit: 50, offset })
      setRows((prev) => (offset ? [...(prev ?? []), ...r] : r)); setMore(r.length === 50)
    } catch (e) { setErr((e as Error).message) }
  }, [action])
  useEffect(() => { load() }, [load])
  const tone = (a: string) => (a.includes('fail') || a.includes('denied') || a.includes('locked') || a.includes('reuse') || a.includes('error') ? 'err' : 'neutral')
  return (
    <div className="space-y-3">
      <ErrorBanner message={err} />
      <input aria-label="Filtrer par action" className={inputCls + ' max-w-xs'} placeholder="Filtrer (ex. login, user, role)" value={action} onChange={(e) => setAction(e.target.value)} />
      {!rows && !err && <Spinner label="Chargement…" />}
      {rows && !rows.length && <p className="text-sm text-zinc-500">Aucune entrée.</p>}
      {!!rows?.length && (
        <Card className="overflow-x-auto p-0">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-zinc-200 uppercase text-zinc-500 dark:border-zinc-800"><tr><th className="px-3 py-2">Date</th><th className="px-3 py-2">Utilisateur</th><th className="px-3 py-2">Action</th><th className="px-3 py-2">Ressource</th><th className="px-3 py-2">IP</th></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.id} className="border-b border-zinc-100 dark:border-zinc-800">
                <td className="whitespace-nowrap px-3 py-1.5">{new Date(r.created_at).toLocaleString('fr-FR')}</td><td className="px-3 py-1.5">{r.user_email ?? '—'}</td>
                <td className="px-3 py-1.5"><Badge tone={tone(r.action)}>{r.action}</Badge></td><td className="max-w-48 truncate px-3 py-1.5 font-mono" title={r.resource}>{r.resource}</td><td className="px-3 py-1.5 font-mono">{r.ip ?? ''}</td>
              </tr>))}</tbody>
          </table>
        </Card>
      )}
      {more && <Button variant="ghost" onClick={() => load(rows?.length ?? 0)}>Afficher plus</Button>}
    </div>
  )
}

export function Security() {
  const { can } = useAuth()
  const manage = can('admin:users'), audit = can('audit:read')
  const [tab, setTab] = useState<'users' | 'roles' | 'audit'>(manage ? 'users' : 'audit')
  if (!manage && !audit) return <Navigate to="/" replace />
  const T = (id: typeof tab, label: string) => (
    <button role="tab" aria-selected={tab === id} onClick={() => setTab(id)} className={`rounded-lg px-3 py-1.5 text-sm font-medium ${tab === id ? 'bg-zinc-100 dark:bg-zinc-800' : 'text-zinc-500 hover:text-zinc-900 dark:hover:text-white'}`}>{label}</button>
  )
  return (
    <div className="mx-auto max-w-5xl p-6">
      <PageTitle title="Sécurité" hint="Utilisateurs, rôles et journal d’audit de votre entreprise." />
      <div role="tablist" className="mb-4 flex gap-1">{manage && T('users', 'Utilisateurs')}{manage && T('roles', 'Rôles')}{audit && T('audit', 'Journal d’audit')}</div>
      {tab === 'users' && manage && <UsersTab />}{tab === 'roles' && manage && <RolesTab />}{tab === 'audit' && audit && <AuditTab />}
    </div>
  )
}
