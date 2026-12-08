import type { AiStatus, Chunk, Conversation, DataSource, DocumentItem, Job, Message, SearchResponse, User } from '../types'

const BASE = '/api/v1'
const KEY = 'elysion_token'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

let onUnauthorized: () => void = () => {}
export const setUnauthorizedHandler = (fn: () => void) => { onUnauthorized = fn }
export const getToken = () => sessionStorage.getItem(KEY)  // sessionStorage : le jeton disparaît à la fermeture de l'onglet
export const setToken = (t: string | null) => (t ? sessionStorage.setItem(KEY, t) : sessionStorage.removeItem(KEY))

function detail(body: unknown, fallback: string): string {
  const d = (body as { detail?: unknown } | null)?.detail
  if (typeof d === 'string') return d
  if (Array.isArray(d) && d.length) return 'Données invalides : ' + d.map((x) => (x as { msg?: string }).msg).join(', ')
  return fallback
}

async function request<T>(method: string, path: string, body?: unknown, auth = true): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const token = getToken()
  if (auth && token) headers.Authorization = `Bearer ${token}`
  let res: Response
  try {
    res = await fetch(BASE + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  } catch {
    throw new ApiError(0, 'Serveur injoignable')
  }
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    if (res.status === 401 && auth) { setToken(null); onUnauthorized() }
    throw new ApiError(res.status, detail(data, `Erreur ${res.status}`))
  }
  return data as T
}

export const api = {
  login: (tenant: string, email: string, password: string) =>
    request<{ access_token: string }>('POST', '/auth/login', { tenant, email, password }, false),
  me: () => request<User>('GET', '/auth/me'),
  conversations: () => request<Conversation[]>('GET', '/conversations'),
  createConversation: () => request<Conversation>('POST', '/conversations'),
  deleteConversation: (id: string) => request<void>('DELETE', `/conversations/${id}`),
  messages: (id: string) => request<Message[]>('GET', `/conversations/${id}/messages`),
  send: (id: string, content: string, use_documents: boolean) =>
    request<Message>('POST', `/conversations/${id}/messages`, { content, use_documents }),
  search: (q: string) => request<SearchResponse>('GET', `/search?q=${encodeURIComponent(q)}&limit=10`),
  documents: () => request<DocumentItem[]>('GET', '/documents'),
  chunks: (id: string) => request<Chunk[]>('GET', `/documents/${id}/chunks`),
  sources: () => request<DataSource[]>('GET', '/data-sources'),
  createSource: (b: { name: string; root: string; acl: string[]; allow_external: boolean }) =>
    request<DataSource>('POST', '/data-sources', { ...b, kind: 'filesystem' }),
  indexSource: (id: string) => request<Job>('POST', `/data-sources/${id}/index`),
  jobs: () => request<Job[]>('GET', '/indexing-jobs'),
  aiStatus: () => request<AiStatus>('GET', '/admin/ai/status'),
}
