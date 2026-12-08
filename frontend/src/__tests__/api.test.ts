import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api, getToken, setToken, setUnauthorizedHandler } from '../services/api'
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
