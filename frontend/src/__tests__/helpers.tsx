import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router-dom'
import App from '../App'
import { AuthProvider } from '../hooks/useAuth'
import { vi } from 'vitest'

type Handler = (body: any, url: string) => { status?: number; json?: unknown }
export interface Call { method: string; url: string; body: any; auth: string | null }

/** Simule le backend : routes "METHODE /chemin" → réponse. */
export function mockBackend(routes: Record<string, Handler>) {
  const calls: Call[] = []
  routes = { 'POST /auth/refresh': () => ({ status: 401, json: { detail: 'Session expirée' } }), ...routes }
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? 'GET'
    const body = init.body ? JSON.parse(init.body as string) : undefined
    const auth = (init.headers as Record<string, string> | undefined)?.Authorization ?? null
    calls.push({ method, url, body, auth })
    const key = `${method} ${url.replace('/api/v1', '').split('?')[0]}`
    const h = routes[key]
    if (!h) return new Response(JSON.stringify({ detail: `route non simulée ${key}` }), { status: 500 })
    const r = h(body, url)
    return new Response(r.status === 204 ? null : JSON.stringify(r.json ?? {}), { status: r.status ?? 200 })
  }))
  return calls
}

export const ME = { id: 'u1', email: 'a@acme.fr', full_name: 'A', tenant_id: 't1', roles: ['admin'], permissions: ['admin:*'] }

export function renderApp(path = '/', ui?: ReactElement) {
  return render(<MemoryRouter initialEntries={[path]}><AuthProvider>{ui ?? <App />}</AuthProvider></MemoryRouter>)
}
