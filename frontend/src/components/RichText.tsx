import type { ReactNode } from 'react'

/** Mise en forme légère et sûre (aucun HTML injecté) : **gras**, `code`, listes, titres et citations [n] cliquables. */
function inline(text: string, onCite?: (n: number) => void, key = ''): ReactNode[] {
  const out: ReactNode[] = []
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\[\d{1,2}\])/g
  let last = 0, m: RegExpExecArray | null, i = 0
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index))
    const t = m[0], k = `${key}-${i++}`
    if (t.startsWith('**')) out.push(<strong key={k} className="font-semibold">{t.slice(2, -2)}</strong>)
    else if (t.startsWith('`')) out.push(<code key={k} className="rounded bg-zinc-100 px-1 py-0.5 font-mono text-[.85em] dark:bg-white/10">{t.slice(1, -1)}</code>)
    else {
      const n = Number(t.slice(1, -1))
      out.push(onCite
        ? <button key={k} onClick={() => onCite(n)} className="mx-0.5 inline-flex h-[18px] min-w-[18px] -translate-y-px items-center justify-center rounded-md bg-violet-100 px-1 align-middle text-[11px] font-semibold text-violet-700 hover:bg-violet-200 dark:bg-violet-500/20 dark:text-violet-200" title={`Source ${n}`}>{n}</button>
        : t)
    }
    last = m.index + t.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

export function RichText({ text, onCite }: { text: string; onCite?: (n: number) => void }) {
  const blocks: ReactNode[] = []
  let list: { ordered: boolean; items: string[] } | null = null
  const flush = () => {
    if (!list) return
    const L = list.ordered ? 'ol' : 'ul'
    blocks.push(<L key={`l${blocks.length}`} className={`my-2 space-y-1 pl-5 ${list.ordered ? 'list-decimal' : 'list-disc'} marker:text-zinc-400`}>
      {list.items.map((it, i) => <li key={i}>{inline(it, onCite, `li${blocks.length}-${i}`)}</li>)}</L>)
    list = null
  }
  text.split('\n').forEach((raw, idx) => {
    const line = raw.trimEnd()
    const ul = /^\s*[-*•]\s+(.*)/.exec(line), ol = /^\s*\d+[.)]\s+(.*)/.exec(line), h = /^#{1,4}\s+(.*)/.exec(line)
    if (ul || ol) {
      const ordered = !!ol
      if (!list || list.ordered !== ordered) { flush(); list = { ordered, items: [] } }
      list.items.push((ul ?? ol)![1]); return
    }
    flush()
    if (h) blocks.push(<p key={idx} className="mb-1 mt-3 font-semibold">{inline(h[1], onCite, `h${idx}`)}</p>)
    else if (line.trim()) blocks.push(<p key={idx} className="my-1.5">{inline(line, onCite, `p${idx}`)}</p>)
  })
  flush()
  return <div className="leading-relaxed">{blocks}</div>
}
