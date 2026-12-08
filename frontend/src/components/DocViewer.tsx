import { useEffect, useState } from 'react'
import { api } from '../services/api'
import type { Chunk } from '../types'
import { ErrorBanner, Modal, Spinner } from './ui'

export function DocViewer({ documentId, title, path, highlight, onClose }: { documentId: string; title: string; path: string; highlight?: number; onClose: () => void }) {
  const [chunks, setChunks] = useState<Chunk[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    api.chunks(documentId).then(setChunks).catch((e) => setErr(e.message))
  }, [documentId])
  return (
    <Modal title={title} onClose={onClose}>
      <p className="mb-3 break-all font-mono text-xs text-zinc-500">{path}</p>
      <ErrorBanner message={err} />
      {!chunks && !err && <Spinner label="Chargement…" />}
      <div className="space-y-3">
        {chunks?.map((c) => (
          <pre key={c.position} className={`whitespace-pre-wrap rounded-lg p-3 font-sans text-sm ${c.position === highlight ? 'bg-indigo-50 ring-1 ring-indigo-300 dark:bg-indigo-950 dark:ring-indigo-800' : 'bg-zinc-50 dark:bg-zinc-950'}`}>{c.content}</pre>
        ))}
      </div>
    </Modal>
  )
}
