import { useEffect, useState, type FormEvent } from 'react'
import { api } from '../services/api'
import { Button, Card, ErrorBanner, Spinner, inputCls } from './ui'
import type { LoginResult, MfaSetup } from '../types'

export const codeInput = inputCls + ' h-11 text-center font-mono text-lg tracking-[0.3em]'

export function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone?: () => void }) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="space-y-3">
      <p className="text-sm text-zinc-500">Codes de secours : chacun ne sert qu’<b>une fois</b>, si vous perdez votre téléphone. Ils ne seront plus affichés — rangez-les en lieu sûr.</p>
      <ul aria-label="Codes de secours" className="grid grid-cols-2 gap-2 rounded-lg bg-zinc-50 p-3 font-mono text-sm dark:bg-white/5">
        {codes.map((c) => <li key={c}>{c}</li>)}
      </ul>
      <div className="flex gap-2">
        <Button variant="ghost" onClick={() => { void navigator.clipboard?.writeText(codes.join('\n')); setCopied(true) }}>{copied ? 'Copiés ✓' : 'Copier'}</Button>
        {onDone && <Button onClick={onDone}>J’ai noté mes codes</Button>}
      </div>
    </div>
  )
}

/** Scanner le QR code puis confirmer avec un premier code. `mfaToken` : configuration imposée pendant la connexion. */
export function MfaEnroll({ mfaToken, onEnabled }: { mfaToken?: string; onEnabled: (r: LoginResult) => void }) {
  const [setup, setSetup] = useState<MfaSetup | null>(null)
  const [code, setCode] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { api.mfaSetup(mfaToken).then(setSetup).catch((e) => setErr((e as Error).message)) }, [mfaToken])
  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null)
    try { onEnabled(await api.mfaEnable(code.trim(), mfaToken)) } catch (x) { setErr((x as Error).message); setCode('') } finally { setBusy(false) }
  }
  if (!setup) return err ? <ErrorBanner message={err} /> : <Spinner label="Préparation…" />
  return (
    <form onSubmit={submit} className="space-y-3">
      <ol className="list-decimal space-y-1 pl-5 text-sm text-zinc-500">
        <li>Ouvrez une application d’authentification (Microsoft Authenticator, Google Authenticator, FreeOTP…).</li>
        <li>Scannez ce QR code, ou saisissez la clé à la main.</li>
        <li>Entrez le code à 6 chiffres affiché.</li>
      </ol>
      <div className="mx-auto w-fit rounded-lg bg-white p-2" aria-label="QR code" dangerouslySetInnerHTML={{ __html: setup.qr_svg }} />
      <p className="break-all text-center font-mono text-xs text-zinc-500" aria-label="Clé secrète">{setup.secret.match(/.{1,4}/g)?.join(' ')}</p>
      <input aria-label="Code à 6 chiffres" className={codeInput} inputMode="numeric" autoComplete="one-time-code" maxLength={7} placeholder="000000" value={code} onChange={(e) => setCode(e.target.value)} required />
      <ErrorBanner message={err} />
      <Button type="submit" disabled={busy} className="w-full">{busy ? 'Vérification…' : 'Activer'}</Button>
    </form>
  )
}

export function MfaCard() {
  const [st, setSt] = useState<{ enabled: boolean; required: boolean; recovery_left: number; available: boolean } | null>(null)
  const [mode, setMode] = useState<'idle' | 'enroll' | 'disable' | 'codes'>('idle')
  const [codes, setCodes] = useState<string[] | null>(null)
  const [code, setCode] = useState(''); const [pw, setPw] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const load = () => api.mfaStatus().then(setSt).catch(() => setSt(null))
  useEffect(() => { load() }, [])
  if (!st || !st.available) return null
  async function act(e: FormEvent) {
    e.preventDefault(); setErr(null)
    try {
      if (mode === 'disable') { await api.mfaDisable(code.trim(), pw); setMode('idle') }
      else setCodes((await api.mfaNewCodes(code.trim())).recovery_codes)
      setCode(''); setPw(''); load()
    } catch (x) { setErr((x as Error).message) }
  }
  return (
    <Card>
      <h2 className="mb-1 font-medium">Double authentification</h2>
      {codes ? <RecoveryCodes codes={codes} onDone={() => { setCodes(null); setMode('idle') }} /> : mode === 'enroll' ? (
        <MfaEnroll onEnabled={(r) => { setCodes(r.recovery_codes ?? []); load() }} />
      ) : (<>
        <p className="mb-3 text-sm text-zinc-500">
          {st.enabled ? <>Active. Un code de votre téléphone est demandé à chaque connexion. Codes de secours restants : <b>{st.recovery_left}</b>.</>
            : <>Protégez votre compte même si votre mot de passe est volé : un code à 6 chiffres sera demandé à chaque connexion.</>}
          {st.required && <> Obligatoire dans votre entreprise.</>}
        </p>
        {!st.enabled && <Button onClick={() => setMode('enroll')}>Activer la double authentification</Button>}
        {st.enabled && mode === 'idle' && <div className="flex flex-wrap gap-2">
          <Button variant="ghost" onClick={() => setMode('codes')}>Nouveaux codes de secours</Button>
          {!st.required && <Button variant="danger" onClick={() => setMode('disable')}>Désactiver</Button>}</div>}
        {(mode === 'disable' || mode === 'codes') && (
          <form onSubmit={act} className="space-y-2">
            <input aria-label="Code de vérification" className={inputCls} placeholder={mode === 'disable' ? 'Code à 6 chiffres ou code de secours' : 'Code à 6 chiffres'} value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" required />
            {mode === 'disable' && <input aria-label="Mot de passe" type="password" className={inputCls} placeholder="Mot de passe" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="current-password" />}
            <ErrorBanner message={err} />
            <div className="flex gap-2"><Button type="submit" variant={mode === 'disable' ? 'danger' : 'primary'}>{mode === 'disable' ? 'Désactiver' : 'Générer'}</Button>
              <Button variant="ghost" onClick={() => { setMode('idle'); setErr(null) }}>Annuler</Button></div>
          </form>)}
      </>)}
    </Card>
  )
}
