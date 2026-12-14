import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { setToken } from '../services/api'
import { ME, mockBackend, renderApp } from './helpers'

const ADMIN = { 'GET /auth/me': () => ({ json: ME }), 'GET /admin/health': () => ({ status: 500 }), 'GET /admin/devices': () => ({ json: [] }),
  'GET /admin/ai/status': () => ({ json: { provider: 'ollama', embedding_provider: 'ollama', deployment_mode: 'onprem', allow_external_ai: false, context_tokens: 4096, reserve_tokens: 512, ollama: { reachable: true } } }) }

describe('Double authentification', () => {
  it('connexion en deux étapes : mot de passe puis code', async () => {
    setToken(null)
    const calls = mockBackend({ 'POST /auth/login': () => ({ json: { access_token: null, mfa_required: true, mfa_token: 'mt' } }),
      'POST /auth/mfa': (b) => b.code === '123456' ? { json: { access_token: 'tok' } } : { status: 401, json: { detail: 'Code invalide' } },
      'GET /auth/me': () => ({ json: ME }), 'GET /conversations': () => ({ json: [] }), 'GET /devices/status': () => ({ json: { online: 0 } }),
      'GET /auth/oidc/config': () => ({ json: { enabled: false, label: '', tenant: '' } }) })
    renderApp('/login')
    await userEvent.type(await screen.findByLabelText('Entreprise'), 'Acme')
    await userEvent.type(screen.getByLabelText('E-mail'), 'a@acme.fr')
    await userEvent.type(screen.getByLabelText('Mot de passe'), 'S3cret!pass')
    await userEvent.click(screen.getByText('Se connecter'))
    const box = await screen.findByLabelText('Code de vérification')
    await userEvent.type(box, '000000{Enter}')
    expect(await screen.findByText('Code invalide')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Code de vérification'), '123456{Enter}')
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/auth/me'))).toBe(true))
    expect(calls.find((c) => c.url.endsWith('/auth/mfa') && c.body.code === '123456')!.body).toEqual({ mfa_token: 'mt', code: '123456' })
    expect(calls.filter((c) => c.url.endsWith('/auth/me')).every((c) => c.auth === 'Bearer tok')).toBe(true)
  })

  it('activation depuis les paramètres : QR, code, codes de secours', async () => {
    setToken('tok')
    const calls = mockBackend({ 'GET /auth/me': () => ({ json: ME }), 'GET /devices': () => ({ json: [] }),
      'GET /auth/mfa': () => ({ json: { enabled: false, required: false, recovery_left: 0, available: true } }),
      'POST /auth/mfa/setup': () => ({ json: { secret: 'JBSWY3DPEHPK3PXP', otpauth_uri: 'otpauth://totp/x', qr_svg: '<svg data-testid="qr"></svg>' } }),
      'POST /auth/mfa/enable': () => ({ json: { access_token: null, recovery_codes: ['AAAAA-BBBBB', 'CCCCC-DDDDD'] } }) })
    renderApp('/settings')
    await userEvent.click(await screen.findByText('Activer la double authentification'))
    expect(await screen.findByTestId('qr')).toBeInTheDocument()
    expect(screen.getByLabelText('Clé secrète')).toHaveTextContent('JBSW Y3DP EHPK 3PXP')
    await userEvent.type(screen.getByLabelText('Code à 6 chiffres'), '654321')
    await userEvent.click(screen.getByText('Activer'))
    expect(await screen.findByLabelText('Codes de secours')).toHaveTextContent('AAAAA-BBBBB')
    expect(calls.find((c) => c.url.endsWith('/mfa/enable'))!.body).toEqual({ code: '654321', mfa_token: null })
  })
})

describe('Connecteurs v1.6 et indexation en arrière-plan', () => {
  it('ajoute un partage SMB après test, suit la tâche et peut l’annuler', async () => {
    setToken('tok')
    let jobs: any[] = []
    const SMB = { id: 's1', name: 'Serveur', kind: 'smb', is_active: true, config: { server: 'srv', share: 'Commun', path: '', acl: ['role:compta'] } }
    let sources: any[] = []
    const calls = mockBackend({ ...ADMIN, 'GET /data-sources': () => ({ json: sources }), 'GET /indexing-jobs': () => ({ json: jobs }),
      'POST /data-sources/smb/test': () => ({ json: { entries: 4 } }),
      'POST /data-sources/smb': () => { sources = [SMB]; return { status: 201, json: SMB } },
      'POST /data-sources/s1/index': () => { jobs = [{ id: 'j1', data_source_id: 's1', status: 'running', stats: { indexed: 12, in_progress: true }, error: null, started_at: 'x', finished_at: null, trigger: 'manual' }]; return { status: 202, json: jobs[0] } },
      'POST /indexing-jobs/j1/cancel': () => { jobs = [{ ...jobs[0], status: 'cancelling' }]; return { json: jobs[0] } },
      'PUT /data-sources/s1/schedule': (b) => { SMB.config = { ...SMB.config, schedule_hours: b.hours } as any; return { json: SMB } } })
    renderApp('/admin')
    await userEvent.type(await screen.findByLabelText('Nom du partage'), 'Serveur')
    await userEvent.type(screen.getByLabelText('Serveur SMB'), 'srv')
    await userEvent.type(screen.getByLabelText('Partage'), 'Commun')
    await userEvent.type(screen.getByLabelText('Mot de passe du partage'), 'pw')
    await userEvent.clear(screen.getByLabelText('Accès au partage')); await userEvent.type(screen.getByLabelText('Accès au partage'), 'role:compta')
    await userEvent.click(screen.getAllByText('Tester la connexion')[0])
    expect(await screen.findByText(/4 élément/)).toBeInTheDocument()
    await userEvent.click(screen.getByText('Ajouter le partage'))
    expect(await screen.findByText('\\\\srv\\Commun')).toBeInTheDocument()
    expect(calls.find((c) => c.url.endsWith('/data-sources/smb'))!.body).toMatchObject({ server: 'srv', share: 'Commun', encrypt: true, acl: ['role:compta'], port: 445 })
    await userEvent.selectOptions(screen.getByLabelText('Planification Serveur'), '24')
    await waitFor(() => expect(calls.find((c) => c.url.endsWith('/schedule'))?.body).toEqual({ hours: 24 }))
    await userEvent.click(screen.getByText('Indexer'))
    expect(await screen.findByText('indexés : 12')).toBeInTheDocument()
    await userEvent.click(screen.getByText('Annuler'))
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/indexing-jobs/j1/cancel'))).toBe(true))
    expect((await screen.findAllByText('annulation…')).length).toBeGreaterThan(0)
  })

  it('formulaire Exchange sur site : test sur la première boîte', async () => {
    setToken('tok')
    const calls = mockBackend({ ...ADMIN, 'GET /data-sources': () => ({ json: [] }), 'GET /indexing-jobs': () => ({ json: [] }),
      'POST /data-sources/ews/test': () => ({ json: { inbox_total: 321 } }) })
    renderApp('/admin')
    await userEvent.type(await screen.findByLabelText('Adresse EWS'), 'https://mail.acme.local/EWS/Exchange.asmx')
    await userEvent.type(screen.getByLabelText('Compte Exchange'), 'ACME\\svc')
    await userEvent.type(screen.getByLabelText('Mot de passe Exchange'), 'pw')
    await userEvent.type(screen.getByLabelText('Boîtes Exchange'), 'alice@acme.fr, bob@acme.fr')
    await userEvent.click(screen.getAllByText('Tester la connexion')[1])
    expect(await screen.findByText(/321 message/)).toBeInTheDocument()
    expect(calls.find((c) => c.url.endsWith('/ews/test'))!.body).toEqual({ url: 'https://mail.acme.local/EWS/Exchange.asmx', username: 'ACME\\svc', password: 'pw', auth: 'NTLM', access: 'delegate', mailbox: 'alice@acme.fr' })
  })
})
