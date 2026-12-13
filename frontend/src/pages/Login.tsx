import { useState, type FormEvent } from 'react'
import { Navigate } from 'react-router-dom'
import { Button, ErrorBanner, Logo, inputCls } from '../components/ui'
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
    <div className="grid min-h-screen lg:grid-cols-2">
      <div className="relative hidden overflow-hidden bg-zinc-950 p-12 text-white lg:flex lg:flex-col">
        <div className="absolute inset-0 bg-[radial-gradient(700px_400px_at_20%_10%,rgba(139,92,246,.35),transparent_60%),radial-gradient(600px_400px_at_90%_90%,rgba(79,70,229,.3),transparent_60%)]" />
        <div className="relative flex items-center gap-3"><Logo size={34} /><span className="text-lg font-semibold tracking-tight">ELYSION</span></div>
        <div className="relative mt-auto max-w-md">
          <h2 className="text-3xl font-semibold leading-tight tracking-tight">Toute la connaissance de votre entreprise, en une question.</h2>
          <p className="mt-4 text-sm leading-relaxed text-zinc-400">Documents, e-mails et procédures retrouvés en quelques secondes, avec leurs sources. Hébergé chez vous : vos données ne quittent pas votre réseau.</p>
          <ul className="mt-8 space-y-2 text-sm text-zinc-300">
            {['Réponses sourcées et vérifiables', 'Droits d’accès respectés à chaque question', 'IA locale, sans envoi vers le cloud'].map((t) => (
              <li key={t} className="flex items-center gap-2"><span className="size-1.5 rounded-full bg-violet-400" />{t}</li>))}
          </ul>
        </div>
      </div>
      <div className="ely-glow flex items-center justify-center p-6">
        <div className="fade-in w-full max-w-sm">
          <div className="mb-8 flex items-center gap-3 lg:hidden"><Logo /><span className="text-lg font-semibold">ELYSION</span></div>
          <h1 className="text-2xl font-semibold tracking-tight">Connexion</h1>
          <p className="mb-7 mt-1 text-sm text-zinc-500">Accédez à l’espace de votre entreprise.</p>
          <form onSubmit={submit} className="space-y-4">
            <label className="block text-sm font-medium">Entreprise<input className={inputCls + ' mt-1.5 h-10'} value={tenant} onChange={(e) => setTenant(e.target.value)} required autoFocus={!tenant} /></label>
            <label className="block text-sm font-medium">E-mail<input className={inputCls + ' mt-1.5 h-10'} type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="username" /></label>
            <label className="block text-sm font-medium">Mot de passe<input className={inputCls + ' mt-1.5 h-10'} type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" /></label>
            <ErrorBanner message={err} />
            <Button type="submit" disabled={busy} className="h-10 w-full">{busy ? 'Connexion…' : 'Se connecter'}</Button>
          </form>
          <p className="mt-8 text-center text-xs text-zinc-400">Connexion chiffrée · Session protégée</p>
        </div>
      </div>
    </div>
  )
}
