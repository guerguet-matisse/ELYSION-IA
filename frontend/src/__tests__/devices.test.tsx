import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { setToken } from '../services/api'
import { ME, mockBackend, renderApp, stream } from './helpers'

const PC = { id: 'd1', name: 'PC-Lea', os: 'windows', paired_at: 'x', last_seen_at: '2026-12-13T10:00:00Z', online: true, stats: { files: 312 } }

describe('Mes PC (agent ELYSION)', () => {
  it('liste, génère un code d’association et retire un PC', async () => {
    setToken('tok')
    let list = [PC]
    const calls = mockBackend({ 'GET /auth/me': () => ({ json: ME }), 'GET /devices': () => ({ json: list }),
      'POST /devices/pairing': () => ({ json: { code: 'ABCD-2345', expires_at: 'x', cert_sha256: 'AB2C94FC' } }),
      'DELETE /devices/d1': () => { list = []; return { status: 204 } } })
    renderApp('/settings')
    const ul = await screen.findByLabelText('PC associés')
    expect(await within(ul).findByText('PC-Lea')).toBeInTheDocument()
    expect(within(ul).getByText(/312 fichier/)).toBeInTheDocument()
    await userEvent.click(screen.getByText('Associer un PC'))
    expect(await screen.findByLabelText('Code d’association')).toHaveTextContent('ABCD-2345')
    expect(screen.getByLabelText('Empreinte du certificat')).toHaveTextContent('AB2C94FC')
    expect(screen.getByText('Ouvrir l’agent de ce PC').closest('a')).toHaveAttribute('href', 'http://127.0.0.1:47615/')
    await userEvent.click(within(ul).getByText('Retirer'))
    await userEvent.click(within(ul).getByText('Confirmer'))
    await waitFor(() => expect(calls.some((c) => c.method === 'DELETE' && c.url.endsWith('/devices/d1'))).toBe(true))
    expect(await screen.findByText('Aucun PC associé.')).toBeInTheDocument()
  })

  it('bouton « Mon PC » si un PC est en ligne ; source locale sans contenu', async () => {
    setToken('tok')
    const src = { n: 1, document_id: 'local:d1:abc', title: 'notes.txt', path: 'PC-Lea — Documents/notes.txt', position: 0, excerpt: '', cited: true, kind: 'local', device: 'PC-Lea' }
    const calls = mockBackend({ 'GET /auth/me': () => ({ json: ME }), 'GET /conversations': () => ({ json: [] }), 'GET /devices/status': () => ({ json: { online: 1 } }),
      'POST /conversations': () => ({ json: { id: 'c1', title: 't', created_at: 'x' } }),
      'POST /conversations/c1/messages/stream': () => stream({ id: 'm1', role: 'assistant', content: 'Le code est 4812 [1].', sources: [src], created_at: 'x' }) })
    renderApp('/')
    const pc = await screen.findByRole('button', { name: /Mon PC/ })
    expect(pc).toHaveAttribute('aria-pressed', 'true')
    await userEvent.type(screen.getByLabelText('Message'), 'code du cadenas ?{Enter}')
    expect(await screen.findByText(/Le code est 4812/)).toBeInTheDocument()
    expect(calls.find((c) => c.url.endsWith('/messages/stream'))!.body).toMatchObject({ local: true })
    await userEvent.click(screen.getByText('notes.txt'))
    const dlg = await screen.findByRole('dialog')
    expect(within(dlg).getByLabelText('Emplacement')).toHaveTextContent('Documents/notes.txt')
    expect(within(dlg).getByText(/ne conserve pas le contenu/)).toBeInTheDocument()
    expect(calls.some((c) => c.url.includes('/documents/local:'))).toBe(false)
    await userEvent.click(within(dlg).getByLabelText(/Fermer/))
    await userEvent.click(pc)
    await userEvent.type(screen.getByLabelText('Message'), 'autre question{Enter}')
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith('/messages/stream')).length).toBe(2))
    expect(calls.filter((c) => c.url.endsWith('/messages/stream'))[1].body).toMatchObject({ local: false })
  })

  it('pas de bouton sans PC en ligne', async () => {
    setToken('tok')
    mockBackend({ 'GET /auth/me': () => ({ json: ME }), 'GET /conversations': () => ({ json: [] }), 'GET /devices/status': () => ({ json: { online: 0 } }) })
    renderApp('/')
    await screen.findByLabelText('Message')
    await new Promise((r) => setTimeout(r, 50))
    expect(screen.queryByRole('button', { name: /Mon PC/ })).not.toBeInTheDocument()
  })
})
