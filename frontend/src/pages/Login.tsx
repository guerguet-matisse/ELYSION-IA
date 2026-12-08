import { useState, type FormEvent } from 'react'
import { Navigate } from 'react-router-dom'
import { Button, Card, ErrorBanner, inputCls } from '../components/ui'
import { useAuth } from '../hooks/useAuth'

export function Login() {
  const { user, login } = useAuth()
  const [tenant, setTenant] = useState(localStorage.getItem('elysion_tenant') ?? '')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (user) return <Navigate to="/" replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true); setErr(null)
    try {
      await login(tenant.trim(), email.trim(), password)
      localStorage.setItem('elysion_tenant', tenant.trim())
    } catch (x) {
      setErr((x as Error).message)
    } finally { setBusy(false) }
  }
  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <Card className="fade-in w-full max-w-sm">
        <h1 className="mb-1 text-2xl font-semibold tracking-tight">ELYSION</h1>
        <p className="mb-5 text-sm text-zinc-500">Connexion à votre espace entreprise</p>
        <form onSubmit={submit} className="space-y-3">
          <label className="block text-sm">Entreprise<input className={inputCls + ' mt-1'} value={tenant} onChange={(e) => setTenant(e.target.value)} required autoFocus={!tenant} /></label>
          <label className="block text-sm">E-mail<input className={inputCls + ' mt-1'} type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="username" /></label>
          <label className="block text-sm">Mot de passe<input className={inputCls + ' mt-1'} type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" /></label>
          <ErrorBanner message={err} />
          <Button type="submit" disabled={busy} className="w-full">{busy ? 'Connexion…' : 'Se connecter'}</Button>
        </form>
      </Card>
    </div>
  )
}
