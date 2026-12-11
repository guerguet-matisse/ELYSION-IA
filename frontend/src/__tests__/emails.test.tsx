import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { ME, mockBackend, renderApp } from './helpers'
import { setToken } from '../services/api'

const mailUser = { ...ME, roles: ['employe'], permissions: ['emails:read', 'chat:use'] }
const item = (o = {}) => ({ id: 'e1', subject: 'Projet Orion - budget', sender: 'dupont@fournisseur.fr', to: ['alice@corp.test'], sent_at: '2026-12-05T10:00:00Z', mailbox: 'alice@corp.test', attachments: 1, ...o })
const detail = { ...item(), recipients: [{ address: 'alice@corp.test', name: 'Alice', kind: 'to' }, { address: 'bob@corp.test', name: '', kind: 'cc' }],
  body: 'Voici le budget du projet Orion : 12000 euros.', document_id: 'd1', attachment_list: [{ filename: 'budget.xlsx', size: 10, mime_type: 'x', searchable: true }, { filename: 'logo.png', size: 5, mime_type: 'image/png', searchable: false }],
  thread: [{ id: 'e2', subject: 'RE: Projet Orion - budget', sender: 'alice@corp.test', sent_at: '2026-12-06T09:00:00Z' }] }
const base = { 'GET /auth/me': () => ({ json: mailUser }), 'GET /conversations': () => ({ json: [] }) }

describe('page E-mails', () => {
  it('filtre (dates converties), affiche le détail, la conversation et résume avec la liste des messages utilisés', async () => {
    setToken('tok')
    const calls = mockBackend({
      ...base,
      'GET /emails': () => ({ json: [item()] }),
      'GET /emails/e1': () => ({ json: detail }),
      'GET /emails/e2': () => ({ json: { ...detail, id: 'e2', subject: 'RE: Projet Orion - budget', thread: [] } }),
      'POST /emails/e1/summarize': () => ({ json: { summary: 'Budget de 12000 € validé [2].', used: [detail.thread[0], { ...detail.thread[0], id: 'e3', subject: 'Autre' }] } }),
    })
    renderApp('/emails')
    await userEvent.type(await screen.findByLabelText('Expéditeur'), 'dupont')
    await userEvent.type(screen.getByLabelText('Du'), '2026-12-01')
    await userEvent.type(screen.getByLabelText('Au'), '2026-12-31')
    await userEvent.click(screen.getByRole('button', { name: 'Rechercher' }))
    await userEvent.click(await screen.findByText('Projet Orion - budget'))
    const q = calls.find((c) => c.url.includes('/emails?'))!.url
    expect(q).toContain('sender=dupont'); expect(q).toContain('date_from=2026-12-01T00%3A00%3A00Z'); expect(q).toContain('date_to=2026-12-31T23%3A59%3A59Z')
    const dlg = await screen.findByRole('dialog')
    expect(within(dlg).getByText(/12000 euros/)).toBeInTheDocument()
    expect(within(dlg).getByText(/budget\.xlsx/)).toBeInTheDocument(); expect(within(dlg).getByText(/logo\.png \(non indexée\)/)).toBeInTheDocument()
    expect(within(dlg).getByText(/bob@corp\.test/)).toBeInTheDocument()  // Cc affiché
    await userEvent.click(within(dlg).getByRole('button', { name: 'Résumer la conversation' }))
    expect(await within(dlg).findByTestId('summary')).toHaveTextContent('Budget de 12000 € validé [2].')
    expect(within(dlg).getByText(/\[2\].*Autre/)).toBeInTheDocument()
    await userEvent.click(within(dlg).getByText(/RE: Projet Orion - budget/, { selector: 'button' }))  // ouvre l'autre message de la conversation
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/emails/e2'))).toBe(true))
  })

  it('affiche l’erreur du serveur (ex. fournisseur IA externe non autorisé) sans planter', async () => {
    setToken('tok')
    mockBackend({ ...base, 'GET /emails': () => ({ json: [item()] }), 'GET /emails/e1': () => ({ json: detail }),
      'POST /emails/e1/summarize': () => ({ status: 403, json: { detail: 'Cette boîte n’est pas autorisée à être envoyée à un fournisseur IA externe' } }) })
    renderApp('/emails')
    await userEvent.click(await screen.findByRole('button', { name: 'Rechercher' }))
    await userEvent.click(await screen.findByText('Projet Orion - budget'))
    await userEvent.click(await screen.findByRole('button', { name: 'Résumer la conversation' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('fournisseur IA externe')
  })

  it('sans emails:read : ni menu ni page', async () => {
    setToken('tok')
    mockBackend({ ...base, 'GET /auth/me': () => ({ json: { ...ME, roles: ['e'], permissions: ['chat:use', 'docs:read'] } }) })
    renderApp('/emails')
    await screen.findByLabelText('Message')
    expect(screen.queryByText('E-mails')).not.toBeInTheDocument()
  })
})

describe('administration : boîtes Microsoft 365', () => {
  const status = { provider: 'ollama', embedding_provider: 'ollama', deployment_mode: 'onprem', allow_external_ai: false, context_tokens: 4096, reserve_tokens: 1024, ollama: { reachable: true, chat_model: 'q', chat_model_available: true, embed_model: 'b', embed_model_available: true } }
  const m365 = { id: 's9', name: 'Direction', kind: 'm365', is_active: true, config: { azure_tenant_id: 'a', client_id: 'b', mailboxes: ['a@x.fr', 'b@x.fr'], days: 90, extra_acl: ['role:direction'] } }
  const adm = { 'GET /auth/me': () => ({ json: ME }), 'GET /admin/ai/status': () => ({ json: status }), 'GET /indexing-jobs': () => ({ json: [] }) }

  it('crée la source (boîtes parsées, secret envoyé une fois puis vidé) et affiche l’erreur « coffre non configuré »', async () => {
    setToken('tok')
    let fail = true
    const calls = mockBackend({ ...adm, 'GET /data-sources': () => ({ json: [] }),
      'POST /data-sources/m365': () => (fail ? { status: 400, json: { detail: 'Coffre de secrets non configuré : définissez ELYSION_VAULT_KEYS' } } : { status: 201, json: m365 }) })
    renderApp('/admin')
    const fill = async () => {
      await userEvent.type(await screen.findByLabelText('Nom de la source M365'), 'Direction')
      await userEvent.type(screen.getByLabelText('Tenant Azure'), '11111111-1111-1111-1111-111111111111')
      await userEvent.type(screen.getByLabelText('ID client'), '22222222-2222-2222-2222-222222222222')
      await userEvent.type(screen.getByLabelText('Secret client'), 'super-secret-123')
      await userEvent.type(screen.getByLabelText('Boîtes'), 'a@x.fr, b@x.fr{enter}c@x.fr')
      await userEvent.type(screen.getByLabelText('Accès supplémentaires'), 'role:direction')
    }
    await fill()
    await userEvent.click(screen.getByRole('button', { name: 'Ajouter les boîtes' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('ELYSION_VAULT_KEYS')
    expect(screen.getByLabelText('Secret client')).toHaveValue('')  // jamais conservé après une erreur
    expect(calls.find((c) => c.url.endsWith('/data-sources/m365'))!.body).toEqual({ name: 'Direction', azure_tenant_id: '11111111-1111-1111-1111-111111111111', client_id: '22222222-2222-2222-2222-222222222222',
      client_secret: 'super-secret-123', mailboxes: ['a@x.fr', 'b@x.fr', 'c@x.fr'], days: 90, extra_acl: ['role:direction'], allow_external: false })
    fail = false
    await userEvent.type(screen.getByLabelText('Secret client'), 'super-secret-123')
    await userEvent.click(screen.getByRole('button', { name: 'Ajouter les boîtes' }))
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
    expect(screen.getByLabelText('Secret client')).toHaveValue('')
  })

  it('source M365 : résumé sans secret, changement de secret, suppression en deux temps', async () => {
    setToken('tok')
    const calls = mockBackend({ ...adm, 'GET /data-sources': () => ({ json: [m365] }),
      'PUT /data-sources/s9/secret': () => ({ status: 204 }), 'DELETE /data-sources/s9': () => ({ status: 204 }) })
    renderApp('/admin')
    expect(await screen.findByText('2 boîte(s) · 90 jours')).toBeInTheDocument()
    expect(screen.getByText('Microsoft 365')).toBeInTheDocument(); expect(screen.getByText('role:direction')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Secret' }))
    await userEvent.type(screen.getByLabelText('Nouveau secret client'), 'nouveau-secret-999')
    await userEvent.click(screen.getByRole('button', { name: 'OK' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({ client_secret: 'nouveau-secret-999' }))
    await userEvent.click(screen.getByRole('button', { name: 'Supprimer' }))
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)  // un seul clic ne supprime rien
    await userEvent.click(screen.getByRole('button', { name: 'Confirmer la suppression' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'DELETE' && c.url.endsWith('/s9'))).toBe(true))
  })
})
