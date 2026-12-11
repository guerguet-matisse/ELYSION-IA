import { useState, type FormEvent } from 'react'
import { Navigate } from 'react-router-dom'
import { Badge, Button, Card, ErrorBanner, Modal, PageTitle, Spinner, inputCls } from '../components/ui'
import { DocViewer } from '../components/DocViewer'
import { useAuth } from '../hooks/useAuth'
import { api } from '../services/api'
import type { EmailDetail, EmailItem, Summary } from '../types'

const fmt = (d: string | null) => (d ? new Date(d).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' }) : '—')

function EmailModal({ id, onClose, onOpen }: { id: string; onClose: () => void; onOpen: (id: string) => void }) {
  const [mail, setMail] = useState<EmailDetail | null>(null)
  const [loaded, setLoaded] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [summary, setSummary] = useState<Summary | null>(null)
  const [busy, setBusy] = useState(false)
  const [viewer, setViewer] = useState(false)
  if (loaded !== id) {
    setLoaded(id); setMail(null); setSummary(null); setErr(null)
    api.email(id).then(setMail).catch((e) => setErr(e.message))
  }
  async function sum() {
    setBusy(true); setErr(null)
    try { setSummary(await api.summarize(id)) } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <Modal title={mail?.subject ?? 'E-mail'} onClose={onClose}>
      <ErrorBanner message={err} />
      {!mail && !err && <Spinner label="Chargement…" />}
      {mail && (
        <div className="space-y-3 text-sm">
          <dl className="grid grid-cols-[5rem_1fr] gap-y-1 text-zinc-600 dark:text-zinc-400">
            <dt>De</dt><dd>{mail.sender}</dd>
            <dt>À</dt><dd>{mail.recipients.filter((r) => r.kind === 'to').map((r) => r.address).join(', ')}</dd>
            {mail.recipients.some((r) => r.kind === 'cc') && <><dt>Cc</dt><dd>{mail.recipients.filter((r) => r.kind === 'cc').map((r) => r.address).join(', ')}</dd></>}
            <dt>Date</dt><dd>{fmt(mail.sent_at)}</dd><dt>Boîte</dt><dd>{mail.mailbox}</dd>
          </dl>
          <pre className="max-h-64 overflow-y-auto whitespace-pre-wrap rounded-lg bg-zinc-50 p-3 font-sans dark:bg-zinc-950">{mail.body}</pre>
          {!!mail.attachment_list.length && (
            <div><div className="mb-1 text-xs font-medium uppercase text-zinc-500">Pièces jointes</div>
              <div className="flex flex-wrap gap-1">{mail.attachment_list.map((a) => <Badge key={a.filename} tone={a.searchable ? 'ok' : 'neutral'}>📎 {a.filename}{a.searchable ? '' : ' (non indexée)'}</Badge>)}</div></div>
          )}
          {!!mail.thread.length && (
            <div><div className="mb-1 text-xs font-medium uppercase text-zinc-500">Conversation ({mail.thread.length + 1} messages)</div>
              <ul className="space-y-1">{mail.thread.map((t) => <li key={t.id}><button className="text-left text-indigo-600 hover:underline dark:text-indigo-400" onClick={() => onOpen(t.id)}>{fmt(t.sent_at)} — {t.sender} — {t.subject}</button></li>)}</ul></div>
          )}
          <div className="flex gap-2">
            <Button onClick={sum} disabled={busy}>{busy ? <Spinner label="Résumé…" /> : 'Résumer la conversation'}</Button>
            {mail.document_id && <Button variant="ghost" onClick={() => setViewer(true)}>Texte indexé</Button>}
          </div>
          {summary && (
            <div className="fade-in rounded-lg border border-indigo-200 bg-indigo-50 p-3 dark:border-indigo-900 dark:bg-indigo-950">
              <div className="whitespace-pre-wrap" data-testid="summary">{summary.summary}</div>
              <ul className="mt-2 space-y-0.5 text-xs text-zinc-500">{summary.used.map((u, i) => <li key={u.id}>[{i + 1}] {fmt(u.sent_at)} — {u.sender} — {u.subject}</li>)}</ul>
            </div>
          )}
        </div>
      )}
      {viewer && mail?.document_id && <DocViewer documentId={mail.document_id} title={mail.subject} path={`mail://${mail.mailbox}`} onClose={() => setViewer(false)} />}
    </Modal>
  )
}

export function Emails() {
  const { can } = useAuth()
  const [f, setF] = useState({ sender: '', recipient: '', subject: '', from: '', to: '' })
  const [rows, setRows] = useState<EmailItem[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  if (!can('emails:read')) return <Navigate to="/" replace />

  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null)
    try {
      setRows(await api.emails({ sender: f.sender.trim(), recipient: f.recipient.trim(), subject: f.subject.trim(),
        date_from: f.from ? `${f.from}T00:00:00Z` : undefined, date_to: f.to ? `${f.to}T23:59:59Z` : undefined }))
    } catch (x) { setErr((x as Error).message); setRows(null) } finally { setBusy(false) }
  }
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value })
  return (
    <div className="mx-auto max-w-5xl p-6">
      <PageTitle title="E-mails" hint="Uniquement les boîtes auxquelles vous avez accès. Pour une question libre, utilisez l’assistant." />
      <form onSubmit={submit} className="mb-4 grid gap-2 sm:grid-cols-5">
        <input aria-label="Expéditeur" className={inputCls} placeholder="Expéditeur" value={f.sender} onChange={set('sender')} />
        <input aria-label="Destinataire" className={inputCls} placeholder="Destinataire" value={f.recipient} onChange={set('recipient')} />
        <input aria-label="Objet" className={inputCls} placeholder="Objet" value={f.subject} onChange={set('subject')} />
        <input aria-label="Du" type="date" className={inputCls} value={f.from} onChange={set('from')} />
        <input aria-label="Au" type="date" className={inputCls} value={f.to} onChange={set('to')} />
        <Button type="submit" disabled={busy} className="sm:col-span-5">Rechercher</Button>
      </form>
      <ErrorBanner message={err} />
      {busy && <Spinner label="Recherche…" />}
      {rows && !rows.length && !busy && <p className="text-sm text-zinc-500">Aucun e-mail.</p>}
      {!!rows?.length && (
        <Card className="overflow-x-auto p-0">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-zinc-200 text-xs uppercase text-zinc-500 dark:border-zinc-800"><tr><th className="px-4 py-2">Date</th><th className="px-4 py-2">De</th><th className="px-4 py-2">Objet</th><th className="px-4 py-2">Boîte</th></tr></thead>
            <tbody>{rows.map((m) => (
              <tr key={m.id} className="border-b border-zinc-100 last:border-0 dark:border-zinc-800">
                <td className="whitespace-nowrap px-4 py-2 text-xs text-zinc-500">{fmt(m.sent_at)}</td><td className="px-4 py-2">{m.sender}</td>
                <td className="px-4 py-2"><button className="text-left font-medium text-indigo-600 hover:underline dark:text-indigo-400" onClick={() => setOpen(m.id)}>{m.subject}</button>{m.attachments > 0 && <span className="ml-2" title="pièces jointes">📎{m.attachments}</span>}</td>
                <td className="px-4 py-2 font-mono text-xs text-zinc-500">{m.mailbox}</td>
              </tr>))}</tbody>
          </table>
        </Card>
      )}
      {open && <EmailModal id={open} onClose={() => setOpen(null)} onOpen={setOpen} />}
    </div>
  )
}
