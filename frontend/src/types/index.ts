export interface User { id: string; email: string; full_name: string; tenant_id: string; roles: string[]; permissions: string[]; mfa_enabled?: boolean }
export interface Conversation { id: string; title: string; created_at: string }
export interface Source { n: number; document_id: string; title: string; path: string; position: number; excerpt: string; cited: boolean
  kind?: 'sql' | 'local'; device?: string; sql?: string; columns?: string[]; rows?: string[][]; row_count?: number; ms?: number }
export interface Message { id: string; role: 'user' | 'assistant' | 'system'; content: string; sources: Source[]; created_at: string; feedback?: number | null }
export interface DocumentItem { id: string; data_source_id: string; path: string; title: string; mime_type: string; index_state: string; meta: { error?: string; chunks?: number; kind?: string }; source_modified_at: string | null }
export interface Chunk { position: number; content: string }
export interface SearchHit { document_id: string; title: string; path: string; position: number; excerpt: string; cos: number | null; lex: number | null; score: number }
export interface SearchResponse { degraded: boolean; hits: SearchHit[] }
export interface DataSource { id: string; name: string; kind: string; config: { root?: string; acl?: string[]; allow_external?: boolean; azure_tenant_id?: string; client_id?: string; mailboxes?: string[]; days?: number; extra_acl?: string[]
  dialect?: SqlDialect; host?: string; port?: number | null; database?: string; username?: string; ssl?: boolean; max_rows?: number; tables?: SqlTableConf[]
  server?: string; share?: string; path?: string; domain?: string; encrypt?: boolean; url?: string; auth?: string; access?: string; schedule_hours?: number }; is_active: boolean }
export interface DeviceItem { id: string; name: string; os: string; paired_at: string | null; last_seen_at: string | null; online: boolean; stats: { files?: number; chunks?: number; folders?: number; unreadable?: number; version?: string }; owner?: string | null }
export type SqlDialect = 'mssql' | 'mysql' | 'postgresql'
export interface SqlColumn { name: string; type: string }
export interface SqlTableInfo { name: string; columns: SqlColumn[]; key: string | null }
export interface SqlTableIn { name: string; label: string; description: string; columns: string[]; key: string | null; title_column: string | null; acl: string[]; index: boolean; analytics: boolean }
export interface SqlTableConf extends SqlTableIn { alias: string; types: Record<string, string> }
export interface SqlConn { dialect: SqlDialect; host: string; port: number | null; database: string; username: string; password: string; ssl: boolean }
export interface Job { id: string; data_source_id: string; status: string; stats: Record<string, number | boolean>; error: string | null; started_at: string | null; finished_at: string | null; trigger?: string; created_at?: string }
export interface SmbConn { server: string; share: string; path: string; username: string; domain: string; password: string; port: number; encrypt: boolean }
export interface EwsConn { url: string; username: string; password: string; auth: 'NTLM' | 'basic'; access: 'delegate' | 'impersonation' }
export interface MfaSetup { secret: string; otpauth_uri: string; qr_svg: string }
export interface LoginResult { access_token: string | null; mfa_required?: boolean; mfa_setup?: boolean; mfa_token?: string | null; recovery_codes?: string[] | null }
export interface HealthCheck { id: string; label: string; level: 'ok' | 'warn' | 'error' | 'off'; detail: string }
export interface Health { status: 'ok' | 'warn' | 'error'; checks: HealthCheck[]; checked_at: string
  backup: null | { last_success: string | null; last_file: string | null; last_size: number | null; count: number | null; keep: number | null; schedule: string | null; last_error: string | null } }
export interface AiStatus {
  provider: string; embedding_provider: string; deployment_mode: string; allow_external_ai: boolean
  context_tokens: number; reserve_tokens: number
  ollama: { reachable: boolean; error?: string; models?: string[]; chat_model?: string; chat_model_available?: boolean; embed_model?: string; embed_model_available?: boolean }
}
export interface AdminUser { id: string; email: string; full_name: string; is_active: boolean; roles: string[]; auth: 'local' | 'ldap' | 'sso'; locked: boolean; created_at: string; mfa?: boolean }
export interface RoleItem { id: string; name: string; permissions: string[]; user_count: number; system: boolean }
export interface AuditEntry { id: string; created_at: string; user_id: string | null; user_email: string | null; action: string; resource: string; ip: string | null; detail: Record<string, unknown> }
export interface EmailItem { id: string; subject: string; sender: string; to: string[]; sent_at: string | null; mailbox: string; attachments: number }
export interface ThreadItem { id: string; subject: string; sender: string; sent_at: string | null }
export interface EmailDetail extends EmailItem { recipients: { address: string; name: string; kind: string }[]; body: string; document_id: string | null; attachment_list: { filename: string; size: number; mime_type: string; searchable: boolean }[]; thread: ThreadItem[] }
export interface Summary { summary: string; used: ThreadItem[] }
export interface M365Form { name: string; azure_tenant_id: string; client_id: string; client_secret: string; mailboxes: string[]; days: number; extra_acl: string[]; allow_external: boolean }
export interface Comparison { similarity: number; added: number; removed: number; summary: string | null
  blocks: { op: 'equal' | 'add' | 'del' | 'skip'; text: string }[]; a: { id: string; title: string; path: string }; b: { id: string; title: string; path: string } }
export interface Dashboard {
  me: { conversations: number; questions_7d: number; questions_per_day: { day: string; n: number }[] }
  documents: { files: number; emails: number; attachments: number; errors: number }
  org: null | { users: number; active_users_7d: number; sources: number; questions_7d: number; security_events_7d: number; ai_errors_7d: number
    failed_jobs: number; last_index: string | null
    feedback?: { up: number; down: number; rate: number | null; comments: { comment: string; at: string }[] }; activity: { day: string; questions: number; searches: number; logins: number }[] }
}
export interface ChatFile { id: string; filename: string; size: number; chunks: number; ocr: boolean; created_at: string }
