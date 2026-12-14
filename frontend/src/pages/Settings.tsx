import { useState, type FormEvent } from 'react'
import { Button, Card, ErrorBanner, PageTitle, inputCls } from '../components/ui'
import { api } from '../services/api'
import { useAuth } from '../hooks/useAuth'
import { useTheme } from '../hooks/useTheme'
import { DevicesCard } from '../components/DevicesCard'
import { MfaCard } from '../components/Mfa'

function PasswordCard() {
  const [cur, setCur] = useState(''); const [nw, setNw] = useState('')
  const [err, setErr] = useState<string | null>(null); const [ok, setOk] = useState(false)
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null); setOk(false)
    try { await api.changePassword(cur, nw); setCur(''); setNw(''); setOk(true) } catch (x) { setErr((x as Error).message) }
  }
  return (
    <Card>
      <h2 className="mb-2 font-medium">Mot de passe</h2>
      <form onSubmit={submit} className="space-y-2">
        <input aria-label="Mot de passe actuel" type="password" className={inputCls} placeholder="Mot de passe actuel" value={cur} onChange={(e) => setCur(e.target.value)} required autoComplete="current-password" />
        <input aria-label="Nouveau mot de passe" type="password" className={inputCls} placeholder="Nouveau (10 car. min., lettres + chiffres/symboles)" value={nw} onChange={(e) => setNw(e.target.value)} required autoComplete="new-password" />
        <ErrorBanner message={err} />
        {ok && <p role="status" className="text-sm text-emerald-600 dark:text-emerald-400">Mot de passe modifié. Vos autres appareils ont été déconnectés.</p>}
        <Button type="submit">Changer le mot de passe</Button>
      </form>
    </Card>
  )
}

export function Settings() {
  const { user, logout } = useAuth()
  const { theme, toggle } = useTheme()
  return (
    <div className="mx-auto max-w-2xl space-y-4 p-6">
      <PageTitle title="Paramètres" />
      <DevicesCard />
      <Card>
        <h2 className="mb-2 font-medium">Compte</h2>
        <dl className="grid grid-cols-[8rem_1fr] gap-y-1 text-sm"><dt className="text-zinc-500">E-mail</dt><dd>{user?.email}</dd><dt className="text-zinc-500">Rôles</dt><dd>{user?.roles.join(', ') || '—'}</dd></dl>
        <Button variant="ghost" className="mt-3" onClick={logout}>Se déconnecter</Button>
      </Card>
      <PasswordCard />
      <MfaCard />
      <Card>
        <h2 className="mb-2 font-medium">Apparence</h2>
        <Button variant="ghost" onClick={toggle}>{theme === 'dark' ? '☀️ Passer en mode clair' : '🌙 Passer en mode sombre'}</Button>
      </Card>
    </div>
  )
}
