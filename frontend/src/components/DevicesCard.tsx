import { useCallback, useEffect, useState } from 'react'
import { api } from '../services/api'
import type { DeviceItem } from '../types'
import { Badge, Button, Card, ErrorBanner, Icon } from './ui'

const ago = (d: string | null) => (d ? new Date(d).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' }) : '—')

/** Paramètres → Mes PC : association de l'agent ELYSION et retrait. */
export function DevicesCard() {
  const [list, setList] = useState<DeviceItem[]>([])
  const [code, setCode] = useState<{ code: string; expires_at: string; cert_sha256?: string | null } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<string | null>(null)
  const load = useCallback(() => { api.devices().then(setList).catch(() => undefined) }, [])
  useEffect(() => { load(); const t = setInterval(load, 15000); return () => clearInterval(t) }, [load])
  async function pair() {
    setErr(null)
    try { setCode(await api.pairingCode()) } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Card>
      <h2 className="mb-1 font-medium">Mes PC</h2>
      <p className="mb-3 text-sm text-zinc-500">Avec l’agent ELYSION, l’assistant cherche aussi dans <b>vos</b> fichiers (Documents, Bureau, Téléchargements…). Ils restent sur votre PC : seuls les passages utiles à vos questions sont lus, puis oubliés. Personne d’autre, administrateur compris, ne peut interroger votre PC.</p>
      <ErrorBanner message={err} />
      <ul className="mb-3 space-y-2" aria-label="PC associés">
        {list.map((d) => (
          <li key={d.id} className="flex items-center justify-between gap-3 rounded-lg border border-zinc-200 p-3 text-sm dark:border-zinc-800">
            <div className="flex min-w-0 items-center gap-3"><Icon name="pc" className="size-5 shrink-0 text-zinc-400" />
              <div className="min-w-0"><div className="flex items-center gap-2 font-medium">{d.name}<Badge tone={d.online ? 'ok' : 'neutral'}>{d.online ? 'en ligne' : 'hors ligne'}</Badge></div>
                <div className="text-xs text-zinc-500">{d.os === 'darwin' ? 'Mac' : d.os === 'windows' ? 'Windows' : d.os} · {d.stats.files ?? 0} fichier(s) indexé(s) · vu le {ago(d.last_seen_at)}</div></div></div>
            {confirm === d.id ? <Button variant="danger" onClick={() => { setConfirm(null); api.revokeDevice(d.id).then(load).catch((e) => setErr(e.message)) }}>Confirmer</Button>
              : <Button variant="ghost" onClick={() => setConfirm(d.id)}>Retirer</Button>}
          </li>))}
        {!list.length && <li className="text-sm text-zinc-500">Aucun PC associé.</li>}
      </ul>
      {code ? (
        <div className="rounded-xl border border-violet-200 bg-violet-50/60 p-4 dark:border-violet-500/30 dark:bg-violet-500/10">
          <p className="text-sm">Sur votre PC, ouvrez <b>Agent ELYSION</b> (menu Démarrer ou Applications), saisissez l’adresse du serveur et ce code :</p>
          <p className="my-2 font-mono text-3xl font-bold tracking-widest" aria-label="Code d’association">{code.code}</p>
          <p className="text-xs text-zinc-500">Valable 10 minutes, une seule fois · adresse du serveur : <span className="font-mono">{window.location.origin}</span></p>
          {code.cert_sha256 && (
            <div className="mt-3 text-xs text-zinc-500">
              <p>Si l’agent demande de confirmer le certificat du serveur, collez cette empreinte (elle doit être identique à celle affichée par l’agent) :</p>
              <div className="mt-1 flex items-center gap-2"><code aria-label="Empreinte du certificat" className="break-all rounded bg-white px-2 py-1 font-mono text-[11px] text-zinc-700 dark:bg-black/30 dark:text-zinc-300">{code.cert_sha256}</code>
                <Button variant="ghost" onClick={() => void navigator.clipboard?.writeText(code.cert_sha256 ?? '')}>Copier</Button></div>
            </div>)}
          <div className="mt-3 flex gap-2"><Button variant="ghost" onClick={() => { setCode(null); load() }}>Terminé</Button>
            <a className="inline-flex items-center rounded-lg px-3 py-2 text-sm text-violet-700 hover:underline dark:text-violet-300" href="http://127.0.0.1:47615/" target="_blank" rel="noreferrer">Ouvrir l’agent de ce PC</a></div>
        </div>) : <Button onClick={pair}>Associer un PC</Button>}
    </Card>
  )
}

/** Administration : liste des PC associés (aucun contenu), retrait possible. */
export function AdminDevicesCard() {
  const [list, setList] = useState<DeviceItem[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const load = useCallback(() => { api.adminDevices().then(setList).catch(() => setList(null)) }, [])
  useEffect(load, [load])
  if (!list) return null
  return (
    <Card>
      <h2 className="mb-1 font-medium">PC associés (agent ELYSION)</h2>
      <p className="mb-3 text-xs text-zinc-500">Vous voyez les appareils, jamais leur contenu ni les recherches. Retirer un PC le déconnecte immédiatement.</p>
      <ErrorBanner message={err} />
      <ul className="space-y-1 text-sm" aria-label="Tous les PC">
        {list.map((d) => (
          <li key={d.id} className="flex items-center justify-between gap-2 border-t border-zinc-100 py-2 first:border-0 dark:border-zinc-800">
            <span>{d.owner} · <b>{d.name}</b> <Badge tone={d.online ? 'ok' : 'neutral'}>{d.online ? 'en ligne' : 'hors ligne'}</Badge></span>
            <Button variant="danger" onClick={() => api.adminRevokeDevice(d.id).then(load).catch((e) => setErr(e.message))}>Retirer</Button>
          </li>))}
        {!list.length && <li className="text-zinc-500">Aucun PC associé.</li>}
      </ul>
    </Card>
  )
}
