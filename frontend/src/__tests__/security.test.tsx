import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { ME, mockBackend, renderApp } from './helpers'
import { setToken } from '../services/api'

const U = (o = {}) => ({ id: 'u1', email: 'a@acme.fr', full_name: 'Admin', is_active: true, roles: ['admin'], auth: 'local', locked: false, created_at: 'x', ...o })
const R = (o = {}) => ({ id: 'r1', name: 'compta', permissions: ['chat:use'], user_count: 1, system: false, ...o })
const base = { 'GET /auth/me': () => ({ json: { ...ME, permissions: ['admin:*'] } }), 'GET /conversations': () => ({ json: [] }), 'GET /admin/permissions': () => ({ json: ['chat:use', 'docs:read', 'admin:users'] }) }

describe('session au chargement', () => {
  it('sans jeton en mémoire, retrouve la session via le cookie (refresh) sans passer par la connexion', async () => {
    const calls = mockBackend({ ...base, 'POST /auth/refresh': () => ({ json: { access_token: 'frais' } }) })
    renderApp('/')
    expect(await screen.findByLabelText('Message')).toBeInTheDocument()
    expect(screen.queryByLabelText(/Mot de passe/)).not.toBeInTheDocument()
    expect(calls.find((c) => c.url.endsWith('/auth/me'))!.auth).toBe('Bearer frais')
  })

  it('se déconnecter appelle /auth/logout et revient à la connexion', async () => {
    setToken('tok')
    const calls = mockBackend({ ...base, 'POST /auth/logout': () => ({ status: 204 }) })
    renderApp('/')
    await userEvent.click(await screen.findByText('Se déconnecter'))
    expect(await screen.findByLabelText(/Entreprise/)).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/auth/logout'))).toBe(true)
  })
})

describe('page Sécurité', () => {
  it('liste les utilisateurs, en crée un, et affiche l’erreur « dernier administrateur »', async () => {
    setToken('tok')
    const calls = mockBackend({
      ...base,
      'GET /admin/users': () => ({ json: [U(), U({ id: 'u2', email: 'eva@acme.fr', roles: ['compta'], locked: true })] }),
      'GET /admin/roles': () => ({ json: [R({ id: 'r0', name: 'admin', system: true }), R()] }),
      'POST /admin/users': () => ({ status: 201, json: U({ id: 'u3' }) }),
      'PATCH /admin/users/u1': () => ({ status: 409, json: { detail: 'Impossible : dernier administrateur actif' } }),
      'PATCH /admin/users/u2': () => ({ json: U({ id: 'u2' }) }),
    })
    renderApp('/security')
    expect(await screen.findByText('eva@acme.fr')).toBeInTheDocument()
    expect(screen.getByText('verrouillé')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('E-mail de l’utilisateur'), 'new@acme.fr')
    await userEvent.type(screen.getByLabelText('Mot de passe initial'), 'Str0ng-passw0rd')
    await userEvent.click(screen.getByLabelText('compta', { selector: 'form input' }))
    await userEvent.click(screen.getByRole('button', { name: 'Créer l’utilisateur' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'POST' && c.url.endsWith('/admin/users'))?.body).toEqual({ email: 'new@acme.fr', full_name: '', password: 'Str0ng-passw0rd', roles: ['compta'] }))
    const table = await screen.findByRole('table')
    const row = within(table).getByText('a@acme.fr').closest('tr')!
    await userEvent.click(within(row).getByRole('button', { name: 'Désactiver' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('dernier administrateur')
    const row2 = screen.getByText('eva@acme.fr').closest('tr')!
    await userEvent.click(within(row2).getByRole('button', { name: 'Déverrouiller' }))
    await waitFor(() => expect(calls.find((c) => c.url.endsWith('/admin/users/u2'))?.body).toEqual({ unlock: true }))
  })

  it('rôles : modification des permissions (PUT) et préréglage « employé »', async () => {
    setToken('tok')
    const calls = mockBackend({
      ...base,
      'GET /admin/roles': () => ({ json: [R({ id: 'r0', name: 'admin', system: true }), R()] }),
      'PUT /admin/roles/r1': () => ({ json: R({ permissions: ['chat:use', 'docs:read'] }) }),
      'POST /admin/roles': () => ({ status: 201, json: R({ id: 'r2', name: 'employe' }) }),
    })
    renderApp('/security')
    await userEvent.click(await screen.findByRole('tab', { name: 'Rôles' }))
    expect(await screen.findByText('tous les droits')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Modifier' }))
    await userEvent.click(screen.getByLabelText('Documents', { selector: 'div.mt-3 input' }))
    await userEvent.click(screen.getByRole('button', { name: 'Enregistrer' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({ permissions: ['chat:use', 'docs:read'] }))
    await userEvent.click(screen.getByRole('button', { name: /Préréglage/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Créer le rôle' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'POST' && c.url.endsWith('/admin/roles'))?.body).toEqual({ name: 'employe', permissions: ['chat:use', 'docs:read'] }))
  })

  it('journal d’audit : affichage et filtre envoyé au serveur', async () => {
    setToken('tok')
    const calls = mockBackend({
      ...base,
      'GET /admin/users': () => ({ json: [U()] }), 'GET /admin/roles': () => ({ json: [] }),
      'GET /admin/audit': (_b, url) => ({ json: [{ id: 'e1', created_at: '2026-12-09T10:00:00Z', user_id: null, user_email: 'a@acme.fr', action: url.includes('action=login') ? 'login.fail' : 'login.ok', resource: 'a@acme.fr', ip: '10.0.0.5', detail: {} }] }),
    })
    renderApp('/security')
    await userEvent.click(await screen.findByRole('tab', { name: 'Journal d’audit' }))
    expect(await screen.findByText('login.ok')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Filtrer par action'), 'login')
    expect(await screen.findByText('login.fail')).toBeInTheDocument()
    expect(calls.some((c) => c.url.includes('action=login'))).toBe(true)
  })

  it('un employé sans droit de sécurité n’a ni le menu ni la page', async () => {
    setToken('tok')
    mockBackend({ ...base, 'GET /auth/me': () => ({ json: { ...ME, roles: ['employe'], permissions: ['chat:use'] } }) })
    renderApp('/security')
    await screen.findByLabelText('Message')
    expect(screen.queryByText(/Sécurité/)).not.toBeInTheDocument()
  })

  it('un auditeur (audit:read seul) voit le journal mais pas les utilisateurs', async () => {
    setToken('tok')
    mockBackend({ ...base, 'GET /auth/me': () => ({ json: { ...ME, roles: ['audit'], permissions: ['audit:read'] } }), 'GET /admin/audit': () => ({ json: [] }) })
    renderApp('/security')
    expect(await screen.findByLabelText('Filtrer par action')).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Utilisateurs' })).not.toBeInTheDocument()
  })
})

describe('paramètres : mot de passe', () => {
  it('envoie l’ancien et le nouveau mot de passe, affiche le succès puis une erreur serveur', async () => {
    setToken('tok')
    let ok = true
    const calls = mockBackend({ ...base, 'POST /auth/change-password': () => (ok ? { status: 204 } : { status: 400, json: { detail: 'Mot de passe actuel incorrect' } }) })
    renderApp('/settings')
    await userEvent.type(await screen.findByLabelText('Mot de passe actuel'), 'ancien-passw0rd')
    await userEvent.type(screen.getByLabelText('Nouveau mot de passe'), 'N3w-passw0rd!')
    await userEvent.click(screen.getByRole('button', { name: 'Changer le mot de passe' }))
    expect(await screen.findByRole('status')).toHaveTextContent('autres appareils')
    expect(calls.find((c) => c.url.endsWith('/change-password'))!.body).toEqual({ current_password: 'ancien-passw0rd', new_password: 'N3w-passw0rd!' })
    ok = false
    await userEvent.type(screen.getByLabelText('Mot de passe actuel'), 'faux')
    await userEvent.type(screen.getByLabelText('Nouveau mot de passe'), 'N3w-passw0rd!')
    await userEvent.click(screen.getByRole('button', { name: 'Changer le mot de passe' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Mot de passe actuel incorrect')
  })
})

describe('connexion unique (SSO)', () => {
  it('affiche le bouton si configurée et pointe vers le démarrage côté serveur', async () => {
    mockBackend({ 'GET /auth/oidc/config': () => ({ json: { enabled: true, label: 'Microsoft', tenant: 'Lumen' } }) })
    renderApp('/login')
    const a = await screen.findByText('Se connecter avec Microsoft')
    expect(a.closest('a')).toHaveAttribute('href', '/api/v1/auth/oidc/start')
    expect(screen.getByText('ou avec un mot de passe')).toBeInTheDocument()
  })

  it('pas de bouton sinon ; erreur de retour traduite', async () => {
    mockBackend({ 'GET /auth/oidc/config': () => ({ json: { enabled: false, label: '', tenant: '' } }) })
    renderApp('/login?sso_error=unknown_user')
    expect(await screen.findByText(/Aucun compte ELYSION n’est associé/)).toBeInTheDocument()
    expect(screen.queryByText(/Se connecter avec/)).not.toBeInTheDocument()
  })
})

describe('santé du système', () => {
  it('affiche les contrôles et l’alerte sauvegarde', async () => {
    setToken('tok')
    mockBackend({ 'GET /auth/me': () => ({ json: { ...ME, permissions: ['admin:*', 'chat:use'] } }), 'GET /admin/ai/status': () => ({ status: 500, json: {} }),
      'GET /admin/health': () => ({ json: { status: 'error', checked_at: 'x', backup: null, checks: [
        { id: 'database', label: 'Base de données', level: 'ok', detail: 'Connectée.' },
        { id: 'backups', label: 'Sauvegardes', level: 'error', detail: 'Aucune sauvegarde réussie.' }] } }) })
    renderApp('/admin')
    const list = await screen.findByLabelText('Contrôles de santé')
    expect(within(list).getByText('Aucune sauvegarde réussie.')).toBeInTheDocument()
    expect(screen.getByText('Action requise')).toBeInTheDocument()
    expect(within(list).getByText('Problème')).toBeInTheDocument()
  })
})
