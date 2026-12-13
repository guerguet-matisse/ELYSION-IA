import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Card, ErrorBanner, Icon, Spinner } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { api } from '../services/api'
import type { Dashboard as D } from '../types'

function Stat({ label, value, hint, tone }: { label: string; value: number | string; hint?: string; tone?: 'warn' }) {
  return (
    <Card className="p-4">
      <div className="text-xs font-medium text-zinc-500">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tabular-nums tracking-tight ${tone === 'warn' ? 'text-amber-600 dark:text-amber-400' : ''}`}>{value}</div>
      {hint && <div className="mt-0.5 text-[11px] text-zinc-400">{hint}</div>}
    </Card>
  )
}

/** Histogramme SVG minimal (aucune bibliothèque) ; valeurs exactes au survol. */
function Bars({ data, label }: { data: { day: string; n: number }[]; label: string }) {
  const max = Math.max(1, ...data.map((d) => d.n))
  const w = 100 / data.length
  return (
    <figure aria-label={label}>
      <svg viewBox="0 0 100 40" preserveAspectRatio="none" className="h-36 w-full">
        {data.map((d, i) => (
          <rect key={d.day} x={i * w + w * 0.18} width={w * 0.64} y={40 - (d.n / max) * 36} height={Math.max((d.n / max) * 36, d.n ? 0.8 : 0.3)} rx="0.8"
            className={d.n ? 'fill-violet-500' : 'fill-zinc-200 dark:fill-white/10'}><title>{`${new Date(d.day).toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' })} : ${d.n}`}</title></rect>))}
      </svg>
      <figcaption className="mt-1 flex justify-between text-[10px] text-zinc-400">
        <span>{new Date(data[0].day).toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' })}</span><span>aujourd’hui</span>
      </figcaption>
    </figure>
  )
}

export function Dashboard() {
  const { user } = useAuth()
  const [d, setD] = useState<D | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { api.dashboard().then(setD).catch((e) => setErr(e.message)) }, [])
  const o = d?.org
  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6">
      <div className="flex items-end justify-between gap-4">
        <div><h1 className="text-xl font-semibold tracking-tight">Tableau de bord</h1><p className="mt-1 text-sm text-zinc-500">{user?.full_name || user?.email}</p></div>
        <Link to="/" className="inline-flex items-center gap-2 rounded-lg bg-zinc-900 px-3 py-2 text-sm font-medium text-white hover:bg-zinc-800 dark:bg-white dark:text-zinc-900"><Icon name="chat" />Poser une question</Link>
      </div>
      <ErrorBanner message={err} />
      {!d && !err && <Spinner label="Chargement…" />}
      {d && (<>
        <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="Mes questions (7 jours)" value={d.me.questions_7d} />
          <Stat label="Mes conversations" value={d.me.conversations} />
          <Stat label="Documents accessibles" value={d.documents.files} hint={d.documents.errors ? `${d.documents.errors} en erreur` : 'tous indexés'} />
          <Stat label="E-mails accessibles" value={d.documents.emails} hint={`${d.documents.attachments} pièce(s) jointe(s)`} />
        </section>
        <Card><h2 className="mb-3 text-sm font-medium">Mes questions sur 14 jours</h2><Bars data={d.me.questions_per_day} label="Mes questions par jour" /></Card>
        {o && (<>
          <h2 className="pt-2 text-sm font-semibold uppercase tracking-wider text-zinc-400">Entreprise</h2>
          <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Utilisateurs actifs (7 jours)" value={`${o.active_users_7d} / ${o.users}`} />
            <Stat label="Questions (7 jours)" value={o.questions_7d} />
            <Stat label="Alertes de sécurité (7 jours)" value={o.security_events_7d} hint="échecs de connexion, accès refusés" tone={o.security_events_7d ? 'warn' : undefined} />
            <Stat label="Sources" value={o.sources} hint={o.failed_jobs ? `${o.failed_jobs} indexation(s) échouée(s)` : o.last_index ? `indexé le ${new Date(o.last_index).toLocaleDateString('fr-FR')}` : 'jamais indexé'} tone={o.failed_jobs ? 'warn' : undefined} />
          </section>
          <Card><h2 className="mb-3 text-sm font-medium">Questions posées dans l’entreprise sur 14 jours</h2><Bars data={o.activity.map((a) => ({ day: a.day, n: a.questions }))} label="Questions par jour" />
            {o.ai_errors_7d > 0 && <p className="mt-3 text-xs text-amber-600 dark:text-amber-400">{o.ai_errors_7d} erreur(s) du moteur IA cette semaine : voir Administration.</p>}</Card>
          {o.feedback && (
            <Card><div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="text-sm font-medium">Satisfaction des utilisateurs (14 jours)</h2>
              <p className="text-sm text-zinc-500">{o.feedback.rate === null ? 'Aucun avis pour l’instant' : <><span className="text-lg font-semibold text-zinc-900 dark:text-white">{o.feedback.rate} %</span> de réponses utiles · {o.feedback.up} 👍 · {o.feedback.down} 👎</>}</p></div>
              {o.feedback.comments.length > 0 && (
                <ul className="mt-3 space-y-1.5 text-sm" aria-label="Remarques des utilisateurs">
                  {o.feedback.comments.map((c, i) => <li key={i} className="rounded-lg bg-zinc-50 px-3 py-2 dark:bg-white/5">« {c.comment} » <span className="text-xs text-zinc-400">— {new Date(c.at).toLocaleDateString('fr-FR')}</span></li>)}
                </ul>)}
              <p className="mt-3 text-xs text-zinc-400">Mesurez la qualité en continu : <code>python -m app.cli eval</code> (voir la documentation).</p></Card>)}
        </>)}
      </>)}
    </div>
  )
}
