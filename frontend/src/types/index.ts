export interface User { id: string; email: string; full_name: string; tenant_id: string; roles: string[]; permissions: string[] }
export interface Conversation { id: string; title: string; created_at: string }
export interface Source { n: number; document_id: string; title: string; path: string; position: number; excerpt: string; cited: boolean }
export interface Message { id: string; role: 'user' | 'assistant' | 'system'; content: string; sources: Source[]; created_at: string }
export interface DocumentItem { id: string; data_source_id: string; path: string; title: string; mime_type: string; index_state: string; meta: { error?: string; chunks?: number }; source_modified_at: string | null }
export interface Chunk { position: number; content: string }
export interface SearchHit { document_id: string; title: string; path: string; position: number; excerpt: string; cos: number | null; lex: number | null; score: number }
export interface SearchResponse { degraded: boolean; hits: SearchHit[] }
export interface DataSource { id: string; name: string; kind: string; config: { root: string; acl: string[]; allow_external?: boolean }; is_active: boolean }
export interface Job { id: string; data_source_id: string; status: string; stats: Record<string, number>; error: string | null; started_at: string | null; finished_at: string | null }
export interface AiStatus {
  provider: string; embedding_provider: string; deployment_mode: string; allow_external_ai: boolean
  context_tokens: number; reserve_tokens: number
  ollama: { reachable: boolean; error?: string; models?: string[]; chat_model?: string; chat_model_available?: boolean; embed_model?: string; embed_model_available?: boolean }
}
export interface AdminUser { id: string; email: string; full_name: string; is_active: boolean; roles: string[]; auth: 'local' | 'ldap'; locked: boolean; created_at: string }
export interface RoleItem { id: string; name: string; permissions: string[]; user_count: number; system: boolean }
export interface AuditEntry { id: string; created_at: string; user_id: string | null; user_email: string | null; action: string; resource: string; ip: string | null; detail: Record<string, unknown> }
