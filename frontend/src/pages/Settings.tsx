import { Button, Card, PageTitle } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { useTheme } from '../hooks/useTheme'

export function Settings() {
  const { user, logout } = useAuth()
  const { theme, toggle } = useTheme()
  return (
    <div className="mx-auto max-w-2xl space-y-4 p-6">
      <PageTitle title="Paramètres" />
      <Card>
        <h2 className="mb-2 font-medium">Compte</h2>
        <dl className="grid grid-cols-[8rem_1fr] gap-y-1 text-sm"><dt className="text-zinc-500">E-mail</dt><dd>{user?.email}</dd><dt className="text-zinc-500">Rôles</dt><dd>{user?.roles.join(', ') || '—'}</dd></dl>
        <Button variant="ghost" className="mt-3" onClick={logout}>Se déconnecter</Button>
      </Card>
      <Card>
        <h2 className="mb-2 font-medium">Apparence</h2>
        <Button variant="ghost" onClick={toggle}>{theme === 'dark' ? '☀️ Passer en mode clair' : '🌙 Passer en mode sombre'}</Button>
      </Card>
    </div>
  )
}
