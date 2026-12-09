import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api, getToken, refreshSession, setToken, setUnauthorizedHandler } from '../services/api'
import { mockBackend } from './helpers'

describe('api', () => {
  beforeEach(() => { setToken(null) })

  it('envoie le jeton Bearer et pas de jeton sur /login', async () => {
    const calls = mockBackend({ 'GET /conversations': () => ({ json: [] }), 'POST /auth/login': () => ({ json: { access_token: 'x' } }) })
    setToken('abc')
    await api.conversations(); await api.login('T', 'e@x.fr', 'p')
    expect(calls[0].auth).toBe('Bearer abc')
    expect(calls[1].auth).toBeNull()
  })

  it('401 : efface le jeton et prévient l’application', async () => {
    mockBackend({ 'GET /documents': () => ({ status: 401, json: { detail: 'Non authentifié' } }) })
    const h = vi.fn(); setUnauthorizedHandler(h); setToken('abc')
    await expect(api.documents()).rejects.toMatchObject({ status: 401, message: 'Non authentifié' })
    expect(getToken()).toBeNull(); expect(h).toHaveBeenCalled()
  })

  it('401 sur /login : message d’erreur sans déconnexion globale', async () => {
    mockBackend({ 'POST /auth/login': () => ({ status: 401, json: { detail: 'Identifiants invalides' } }) })
    const h = vi.fn(); setUnauthorizedHandler(h)
    await expect(api.login('T', 'e', 'p')).rejects.toThrow('Identifiants invalides')
    expect(h).not.toHaveBeenCalled()
  })

  it('erreurs 422, 503 et réseau', async () => {
    mockBackend({
      'POST /conversations/c1/messages': () => ({ status: 503, json: { detail: 'Moteur IA indisponible' } }),
      'GET /search': () => ({ status: 422, json: { detail: [{ msg: 'trop court' }] } }),
    })
    await expect(api.send('c1', 'x', true)).rejects.toThrow('Moteur IA indisponible')
    await expect(api.search('a')).rejects.toThrow('Données invalides : trop court')
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('fail') }))
    await expect(api.me()).rejects.toBeInstanceOf(ApiError)
    await expect(api.me()).rejects.toThrow('Serveur injoignable')
  })

  it('204 sans corps', async () => {
    mockBackend({ 'DELETE /conversations/c1': () => ({ status: 204 }) })
    await expect(api.deleteConversation('c1')).resolves.toBeUndefined()
  })
})

describe('session (jeton en mémoire + cookie de rafraîchissement)', () => {
  beforeEach(() => { setToken(null) })

  it('401 → un rafraîchissement, puis la requête est rejouée avec le nouveau jeton', async () => {
    let n = 0
    const calls = mockBackend({
      'GET /documents': () => (++n === 1 ? { status: 401, json: { detail: 'expiré' } } : { json: [] }),
      'POST /auth/refresh': () => ({ json: { access_token: 'neuf' } }),
    })
    setToken('vieux')
    await expect(api.documents()).resolves.toEqual([])
    expect(calls.map((c) => c.url.replace('/api/v1', ''))).toEqual(['/documents', '/auth/refresh', '/documents'])
    expect(calls[2].auth).toBe('Bearer neuf')
    expect(getToken()).toBe('neuf')
  })

  it('plusieurs requêtes expirées en même temps : un seul rafraîchissement', async () => {
    let first = 0
    const calls = mockBackend({
      'GET /documents': (_b, _u) => (first++ < 2 ? { status: 401, json: { detail: 'x' } } : { json: [] }),
      'GET /conversations': () => ({ json: [] }),
      'POST /auth/refresh': () => ({ json: { access_token: 'neuf' } }),
    })
    setToken('vieux')
    await Promise.all([api.documents(), api.documents()])
    expect(calls.filter((c) => c.url.endsWith('/auth/refresh')).length).toBe(1)
  })

  it('rafraîchissement refusé : déconnexion, pas de boucle', async () => {
    const calls = mockBackend({ 'GET /documents': () => ({ status: 401, json: { detail: 'x' } }) })
    const h = vi.fn(); setUnauthorizedHandler(h); setToken('vieux')
    await expect(api.documents()).rejects.toMatchObject({ status: 401 })
    expect(h).toHaveBeenCalledTimes(1); expect(getToken()).toBeNull()
    expect(calls.filter((c) => c.url.endsWith('/documents')).length).toBe(1)
  })

  it('le refresh et le logout envoient l’en-tête anti-CSRF', async () => {
    const seen: Record<string, string>[] = []
    vi.stubGlobal('fetch', vi.fn(async (_u: string, init: RequestInit) => { seen.push(init.headers as Record<string, string>); return new Response('{"access_token":"t"}', { status: 200 }) }))
    await refreshSession(); await api.logout()
    expect(seen.every((h) => h['X-Requested-With'] === 'elysion')).toBe(true)
  })
})
