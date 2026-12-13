import type { Source } from '../types'
import { Modal } from './ui'

/** Source « données » : la requête réellement exécutée (contrôlée, lecture seule) et son résultat. */
export function SqlViewer({ s, onClose }: { s: Source; onClose: () => void }) {
  const cols = s.columns ?? [], rows = s.rows ?? []
  return (
    <Modal title={s.title} onClose={onClose}>
      <p className="mb-2 text-xs text-zinc-500">Requête générée par l’IA, vérifiée par le serveur (tables et colonnes autorisées pour vous, lecture seule) puis exécutée{s.ms != null ? ` en ${s.ms} ms` : ''}.</p>
      <pre aria-label="Requête SQL" className="mb-4 overflow-x-auto whitespace-pre-wrap rounded-lg bg-zinc-950 p-3 font-mono text-xs text-violet-200">{s.sql}</pre>
      <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
        <table className="w-full text-left text-sm" aria-label="Résultat">
          <thead className="bg-zinc-50 text-xs text-zinc-500 dark:bg-white/5"><tr>{cols.map((c) => <th key={c} className="px-3 py-2 font-medium">{c}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i} className="border-t border-zinc-100 dark:border-zinc-800">{r.map((v, j) => <td key={j} className="px-3 py-1.5 tabular-nums">{v}</td>)}</tr>)}</tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-zinc-400">{s.row_count ?? rows.length} ligne(s){(s.row_count ?? 0) > rows.length ? ` — ${rows.length} affichées` : ''}</p>
    </Modal>
  )
}
