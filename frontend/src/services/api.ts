import type { Health, AdminUser, ChatFile, Comparison, Dashboard, AiStatus, AuditEntry, EmailDetail, EmailItem, M365Form, RoleItem, Summary, Chunk, Conversation, DataSource, DocumentItem, Job, Message, SearchResponse, User, SqlConn, SqlTableConf, SqlTableIn, SqlTableInfo, DeviceItem, SmbConn, EwsConn, MfaSetup, LoginResult } from '../types'

const BASE = '/api/v1'
const CSRF = { 'X-Requested-With': 'elysion' }

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

let onUnauthorized: () => void = () => {}
export const setUnauthorizedHandler = (fn: () => void) => { onUnauthorized = fn }
// Jeton d'accès (15 min) gardé en mémoire uniquement : jamais dans le stockage du navigateur.
// Le jeton de rafraîchissement vit dans un cookie httpOnly inaccessible au JavaScript.
let token: string | null = null
export const getToken = () => token
export const setToken = (t: string | null) => { token = t }

let refreshing: Promise<string | null> | null = null
async function doRefresh(): Promise<string | null> {
  try {
    const res = await fetch(BASE + '/auth/refresh', { method: 'POST', headers: CSRF })
    if (!res.ok) return null
    token = ((await res.json()) as { access_token: string }).access_token
    return token
  } catch { return null }
}
/** Un seul rafraîchissement à la fois, même si plusieurs requêtes expirent ensemble. */
export const refreshSession = () => (refreshing ??= doRefresh().finally(() => { refreshing = null }))

function detail(body: unknown, fallback: string): string {
  const d = (body as { detail?: unknown } | null)?.detail
  if (typeof d === 'string') return d
  if (Array.isArray(d) && d.length) return 'Données invalides : ' + d.map((x) => (x as { msg?: string }).msg).join(', ')
  return fallback
}

async function request<T>(method: string, path: string, body?: unknown, auth = true, retried = false): Promise<T> {
  const headers: Record<string, string> = {}
  const form = body instanceof FormData
  if (body !== undefined && !form) headers['Content-Type'] = 'application/json'
  const token = getToken()
  if (auth && token) headers.Authorization = `Bearer ${token}`
  let res: Response
  try {
    res = await fetch(BASE + path, { method, headers, body: body === undefined ? undefined : form ? (body as FormData) : JSON.stringify(body) })
  } catch {
    throw new ApiError(0, 'Serveur injoignable')
  }
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    if (res.status === 401 && auth) {
      if (!retried && (await refreshSession())) return request<T>(method, path, body, auth, true)
      setToken(null); onUnauthorized()
    }
    throw new ApiError(res.status, detail(data, `Erreur ${res.status}`))
  }
  return data as T
}

/** POST diffusé (Server-Sent Events) : appelle onDelta à chaque morceau, renvoie la donnée de l'événement « done ». */
async function streamPost<T>(path: string, body: unknown, onDelta: (t: string) => void): Promise<T> {
  const go = () => {
    const headers: Record<string, string> = { 'Content-Type': 'application/json', Accept: 'text/event-stream' }
    const t = getToken()
    if (t) headers.Authorization = `Bearer ${t}`
    return fetch(BASE + path, { method: 'POST', headers, body: JSON.stringify(body) })
  }
  let res: Response
  try {
    res = await go()
    if (res.status === 401 && (await refreshSession())) res = await go()
  } catch {
    throw new ApiError(0, 'Serveur injoignable')
  }
  if (!res.ok || !res.body) {
    const data = await res.json().catch(() => null)
    if (res.status === 401) { setToken(null); onUnauthorized() }
    throw new ApiError(res.status, detail(data, `Erreur ${res.status}`))
  }
  const reader = res.body.getReader()
  const dec = new TextDecoder()
  let buf = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (value) buf += dec.decode(value, { stream: true })
    let i: number
    while ((i = buf.indexOf('\n\n')) >= 0) {
      const block = buf.slice(0, i); buf = buf.slice(i + 2)
      let ev = 'message', data = ''
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) ev = line.slice(6).trim()
        else if (line.startsWith('data:')) data += line.slice(5).trim()
      }
      const payload = data ? JSON.parse(data) : {}
      if (ev === 'delta') onDelta(payload.t ?? '')
      else if (ev === 'done') return payload as T
      else if (ev === 'error') throw new ApiError(503, payload.detail ?? 'Moteur IA indisponible')
    }
    if (done) throw new ApiError(0, 'Connexion interrompue pendant la réponse')
  }
}

export const api = {
  files: (cid: string) => request<ChatFile[]>('GET', `/conversations/${cid}/files`),
  uploadFile: (cid: string, file: File) => { const f = new FormData(); f.append('file', file); return request<ChatFile>('POST', `/conversations/${cid}/files`, f) },
  deleteFile: (cid: string, fid: string) => request<void>('DELETE', `/conversations/${cid}/files/${fid}`),
  sendStream: (id: string, content: string, use_documents: boolean, general_fallback: boolean, onDelta: (t: string) => void, data: 'auto' | 'only' | 'off' = 'auto', local = true) =>
    streamPost<Message>(`/conversations/${id}/messages/stream`, { content, use_documents, general_fallback, data, local }, onDelta),
  devices: () => request<DeviceItem[]>('GET', '/devices'),
  deviceStatus: () => request<{ online: number }>('GET', '/devices/status'),
  pairingCode: (name = '') => request<{ code: string; expires_at: string; cert_sha256?: string | null }>('POST', '/devices/pairing', { name }),
  revokeDevice: (id: string) => request<void>('DELETE', `/devices/${id}`),
  adminDevices: () => request<DeviceItem[]>('GET', '/admin/devices'),
  adminRevokeDevice: (id: string) => request<void>('DELETE', `/admin/devices/${id}`),
  sqlTest: (c: SqlConn) => request<{ tables: SqlTableInfo[] }>('POST', '/data-sources/sql/test', c),
  createSqlSource: (b: SqlConn & { name: string; tables: SqlTableIn[]; max_rows: number; allow_external: boolean }) => request<DataSource>('POST', '/data-sources/sql', b),
  sqlTables: (id: string) => request<{ tables: SqlTableInfo[]; configured: SqlTableConf[] }>('GET', `/data-sources/${id}/sql/tables`),
  setSqlTables: (id: string, tables: SqlTableIn[]) => request<DataSource>('PUT', `/data-sources/${id}/sql/tables`, tables),
  compare: (a: string, b: string, summarize = false) => request<Comparison>('POST', '/documents/compare', { a, b, summarize }),
  dashboard: () => request<Dashboard>('GET', '/dashboard'),
  emails: (p: Record<string, string | undefined>) => {
    const q = new URLSearchParams(); Object.entries(p).forEach(([k, v]) => v && q.set(k, v)); q.set('limit', '50')
    return request<EmailItem[]>('GET', `/emails?${q}`)
  },
  email: (id: string) => request<EmailDetail>('GET', `/emails/${id}`),
  summarize: (id: string) => request<Summary>('POST', `/emails/${id}/summarize`),
  createM365Source: (b: M365Form) => request<DataSource>('POST', '/data-sources/m365', b),
  setSourceSecret: (id: string, client_secret: string) => request<void>('PUT', `/data-sources/${id}/secret`, { client_secret }),
  deleteSource: (id: string) => request<void>('DELETE', `/data-sources/${id}`),
  logout: async () => { await fetch(BASE + '/auth/logout', { method: 'POST', headers: CSRF }).catch(() => {}); token = null },
  changePassword: (current_password: string, new_password: string) =>
    request<void>('POST', '/auth/change-password', { current_password, new_password }),
  users: () => request<AdminUser[]>('GET', '/admin/users'),
  createUser: (b: { email: string; full_name: string; password: string; roles: string[] }) => request<AdminUser>('POST', '/admin/users', b),
  patchUser: (id: string, b: { is_active?: boolean; roles?: string[]; unlock?: boolean }) => request<AdminUser>('PATCH', `/admin/users/${id}`, b),
  resetPassword: (id: string, password: string) => request<void>('POST', `/admin/users/${id}/reset-password`, { password }),
  roles: () => request<RoleItem[]>('GET', '/admin/roles'),
  createRole: (name: string, permissions: string[]) => request<RoleItem>('POST', '/admin/roles', { name, permissions }),
  updateRole: (id: string, permissions: string[]) => request<RoleItem>('PUT', `/admin/roles/${id}`, { permissions }),
  deleteRole: (id: string) => request<void>('DELETE', `/admin/roles/${id}`),
  permissionsCatalog: () => request<string[]>('GET', '/admin/permissions'),
  audit: (p: { action?: string; limit?: number; offset?: number }) => {
    const q = new URLSearchParams(); if (p.action) q.set('action', p.action); q.set('limit', String(p.limit ?? 50)); q.set('offset', String(p.offset ?? 0))
    return request<AuditEntry[]>('GET', `/admin/audit?${q}`)
  },
  login: (tenant: string, email: string, password: string) =>
    request<LoginResult>('POST', '/auth/login', { tenant, email, password }, false),
  mfaLogin: (mfa_token: string, code: string) => request<LoginResult>('POST', '/auth/mfa', { mfa_token, code }, false),
  mfaStatus: () => request<{ enabled: boolean; required: boolean; recovery_left: number; available: boolean }>('GET', '/auth/mfa'),
  mfaSetup: (mfa_token?: string) => request<MfaSetup>('POST', '/auth/mfa/setup', { mfa_token: mfa_token ?? null }, !mfa_token),
  mfaEnable: (code: string, mfa_token?: string) => request<LoginResult>('POST', '/auth/mfa/enable', { code, mfa_token: mfa_token ?? null }, !mfa_token),
  mfaDisable: (code: string, password: string) => request<void>('POST', '/auth/mfa/disable', { code, password }),
  mfaNewCodes: (code: string) => request<{ recovery_codes: string[] }>('POST', '/auth/mfa/recovery-codes', { code }),
  resetMfa: (id: string) => request<void>('POST', `/admin/users/${id}/mfa-reset`),
  me: () => request<User>('GET', '/auth/me'),
  conversations: () => request<Conversation[]>('GET', '/conversations'),
  createConversation: () => request<Conversation>('POST', '/conversations'),
  deleteConversation: (id: string) => request<void>('DELETE', `/conversations/${id}`),
  feedback: (cid: string, mid: string, rating: -1 | 0 | 1, comment = '') =>
    request<void>('PUT', `/conversations/${cid}/messages/${mid}/feedback`, { rating, comment }),
  oidcConfig: () => request<{ enabled: boolean; label: string; tenant: string }>('GET', '/auth/oidc/config'),
  messages: (id: string) => request<Message[]>('GET', `/conversations/${id}/messages`),
  send: (id: string, content: string, use_documents: boolean, general_fallback = false) =>
    request<Message>('POST', `/conversations/${id}/messages`, { content, use_documents, general_fallback }),
  search: (q: string) => request<SearchResponse>('GET', `/search?q=${encodeURIComponent(q)}&limit=10`),
  documents: () => request<DocumentItem[]>('GET', '/documents'),
  chunks: (id: string) => request<Chunk[]>('GET', `/documents/${id}/chunks`),
  sources: () => request<DataSource[]>('GET', '/data-sources'),
  createSource: (b: { name: string; root: string; acl: string[]; allow_external: boolean }) =>
    request<DataSource>('POST', '/data-sources', { ...b, kind: 'filesystem' }),
  indexSource: (id: string) => request<Job>('POST', `/data-sources/${id}/index`),
  jobs: () => request<Job[]>('GET', '/indexing-jobs'),
  cancelJob: (id: string) => request<Job>('POST', `/indexing-jobs/${id}/cancel`),
  setSchedule: (id: string, hours: number) => request<DataSource>('PUT', `/data-sources/${id}/schedule`, { hours }),
  smbTest: (c: SmbConn) => request<{ entries: number }>('POST', '/data-sources/smb/test', c),
  createSmbSource: (b: SmbConn & { name: string; acl: string[] }) => request<DataSource>('POST', '/data-sources/smb', b),
  ewsTest: (c: EwsConn & { mailbox: string }) => request<{ inbox_total: number }>('POST', '/data-sources/ews/test', c),
  createEwsSource: (b: EwsConn & { name: string; mailboxes: string[]; days: number; extra_acl: string[] }) => request<DataSource>('POST', '/data-sources/ews', b),
  health: () => request<Health>('GET', '/admin/health'),
  aiStatus: () => request<AiStatus>('GET', '/admin/ai/status'),
}
