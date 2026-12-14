import { useEffect, useState, type FormEvent } from 'react'
import { Navigate, useSearchParams } from 'react-router-dom'
import { api } from '../services/api'
import { Button, ErrorBanner, Logo, inputCls } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { MfaEnroll, RecoveryCodes, codeInput } from '../components/Mfa'

const SSO_ERRORS: Record<string, string> = {
  state: 'La connexion a expiré ou a été interrompue. Réessayez.',
  denied: 'Connexion annulée.',
  unknown_user: 'Aucun compte ELYSION n’est associé à cette adresse. Contactez votre administrateur.',
  disabled: 'Votre compte est désactivé. Contactez votre administrateur.',
  conflict: 'Ce compte est déjà lié à une autre identité. Contactez votre administrateur.',
  domain: 'Le domaine de votre adresse n’est pas autorisé.',
  no_email: 'Votre compte ne fournit pas d’adresse e-mail.',
  unavailable: 'Le service de connexion est momentanément indisponible. Réessayez plus tard.',
}

export function Login() {
  const { user, login, finish } = useAuth()
  const [step, setStep] = useState<{ kind: 'code' | 'setup'; token: string } | null>(null)
  const [code, setCode] = useState('')
  const [codes, setCodes] = useState<{ list: string[]; token: string } | null>(null)
  const [tenant, setTenant] = useState(localStorage.getItem('elysion_tenant') ?? '')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [params] = useSearchParams()
  const [sso, setSso] = useState<{ enabled: boolean; label: string } | null>(null)
  const ssoErr = params.get('sso_error')
  useEffect(() => { api.oidcConfig().then(setSso).catch(() => setSso(null)) }, [])
  if (user && !codes) return <Navigate to="/" replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true); setErr(null)
    try {
      const r = await login(tenant.trim(), email.trim(), password)
      localStorage.setItem('elysion_tenant', tenant.trim())
      if (r.mfa_token) { setStep({ kind: r.mfa_setup ? 'setup' : 'code', token: r.mfa_token }); setPassword('') }
    } catch (x) {
      setErr((x as Error).message)
    } finally { setBusy(false) }
  }
  async function verify(e: FormEvent) {
    e.preventDefault()
    if (!step) return
    setBusy(true); setErr(null)
    try {
      const r = await api.mfaLogin(step.token, code.trim())
      if (r.access_token) await finish(r.access_token)
    } catch (x) {
      setErr((x as Error).message); setCode('')
      if ((x as Error).message.startsWith('Étape expirée') || (x as Error).message === 'Identifiants invalides') setStep(null)
    } finally { setBusy(false) }
  }
  const back = <button type="button" className="mt-4 w-full text-center text-xs text-zinc-500 hover:underline" onClick={() => { setStep(null); setErr(null); setCode('') }}>← Revenir à la connexion</button>
  const panel = codes ? (<>
    <h1 className="text-2xl font-semibold tracking-tight">Double authentification activée</h1>
    <div className="mt-5"><RecoveryCodes codes={codes.list} onDone={() => { const t = codes.token; setCodes(null); void finish(t) }} /></div>
  </>) : step?.kind === 'setup' ? (<>
    <h1 className="text-2xl font-semibold tracking-tight">Sécurisez votre compte</h1>
    <p className="mb-5 mt-1 text-sm text-zinc-500">Votre entreprise exige la double authentification.</p>
    <MfaEnroll mfaToken={step.token} onEnabled={(r) => { setStep(null); setCodes({ list: r.recovery_codes ?? [], token: r.access_token ?? '' }) }} />
    {back}
  </>) : step?.kind === 'code' ? (<>
    <h1 className="text-2xl font-semibold tracking-tight">Code de vérification</h1>
    <p className="mb-7 mt-1 text-sm text-zinc-500">Saisissez le code à 6 chiffres de votre application d’authentification, ou un code de secours.</p>
    <form onSubmit={verify} className="space-y-4">
      <input aria-label="Code de vérification" className={codeInput} autoFocus inputMode="text" autoComplete="one-time-code" maxLength={20} placeholder="000000" value={code} onChange={(e) => setCode(e.target.value)} required />
      <ErrorBanner message={err} />
      <Button type="submit" disabled={busy} className="h-10 w-full">{busy ? 'Vérification…' : 'Valider'}</Button>
    </form>
    {back}
  </>) : null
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
          {panel ?? <>
          <h1 className="text-2xl font-semibold tracking-tight">Connexion</h1>
          <p className="mb-7 mt-1 text-sm text-zinc-500">Accédez à l’espace de votre entreprise.</p>
          {ssoErr && <div className="mb-4"><ErrorBanner message={SSO_ERRORS[ssoErr] ?? 'La connexion unique a échoué. Contactez votre administrateur.'} /></div>}
          {sso?.enabled && (<>
            <a href="/api/v1/auth/oidc/start" className="flex h-10 w-full items-center justify-center gap-2 rounded-lg border border-zinc-200 bg-white text-sm font-medium shadow-sm transition hover:bg-zinc-50 dark:border-white/10 dark:bg-zinc-900 dark:hover:bg-zinc-800">
              Se connecter avec {sso.label}</a>
            <div className="my-5 flex items-center gap-3 text-xs text-zinc-400"><span className="h-px flex-1 bg-zinc-200 dark:bg-white/10" />ou avec un mot de passe<span className="h-px flex-1 bg-zinc-200 dark:bg-white/10" /></div>
          </>)}
          <form onSubmit={submit} className="space-y-4">
            <label className="block text-sm font-medium">Entreprise<input className={inputCls + ' mt-1.5 h-10'} value={tenant} onChange={(e) => setTenant(e.target.value)} required autoFocus={!tenant} /></label>
            <label className="block text-sm font-medium">E-mail<input className={inputCls + ' mt-1.5 h-10'} type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="username" /></label>
            <label className="block text-sm font-medium">Mot de passe<input className={inputCls + ' mt-1.5 h-10'} type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" /></label>
            <ErrorBanner message={err} />
            <Button type="submit" disabled={busy} className="h-10 w-full">{busy ? 'Connexion…' : 'Se connecter'}</Button>
          </form>
          </>}
          <p className="mt-8 text-center text-xs text-zinc-400">Connexion chiffrée · Session protégée</p>
        </div>
      </div>
    </div>
  )
}
