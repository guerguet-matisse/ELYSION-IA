import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { ME, mockBackend, renderApp, stream } from './helpers'
import { setToken } from '../services/api'

const base = { 'GET /auth/me': () => ({ json: ME }), 'GET /conversations': () => ({ json: [{ id: 'c9', title: 'Ancienne', created_at: 'x' }] }) }
const file = (o = {}) => ({ id: 'f1', filename: 'devis.pdf', size: 52000, chunks: 2, ocr: false, created_at: 'x', ...o })

describe('fichiers joints à la conversation', () => {
  it('joint un fichier (conversation créée), l’affiche, l’envoie en multipart, puis pose la question', async () => {
    setToken('tok')
    const calls = mockBackend({ ...base,
      'POST /conversations': () => ({ status: 201, json: { id: 'c1', title: 'Nouvelle conversation', created_at: 'x' } }),
      'POST /conversations/c1/files': () => ({ status: 201, json: file({ ocr: true }) }),
      'POST /conversations/c1/messages/stream': () => stream({ id: 'm', role: 'assistant', content: 'Le devis s’élève à 6 800 € [1].', created_at: 'x',
        sources: [{ n: 1, document_id: 'f1', title: 'devis', path: '(joint) devis.pdf', position: 0, excerpt: 'x', cited: true }] }) })
    const { container } = renderApp('/')
    await screen.findByLabelText('Message')
    const input = container.querySelector('input[type=file]') as HTMLInputElement
    await userEvent.upload(input, new File(['%PDF devis'], 'devis.pdf', { type: 'application/pdf' }))
    expect(await screen.findByText('devis.pdf')).toBeInTheDocument()
    expect(screen.getByText(/OCR/)).toBeInTheDocument()
    const up = calls.find((c) => c.url.endsWith('/conversations/c1/files'))!
    expect(up.body).toBeInstanceOf(FormData)
    expect((up.body as FormData).get('file')).toBeInstanceOf(File)
    expect(up.auth).toBe('Bearer tok')
    expect(screen.getByLabelText('Message')).toHaveAttribute('placeholder', 'Posez une question sur vos fichiers…')
    await userEvent.type(screen.getByLabelText('Message'), 'Combien coûte le devis ?{Enter}')
    expect(await screen.findByText('(joint) devis.pdf')).toBeInTheDocument()
  })

  it('erreur de format / taille : message clair, rien n’est ajouté', async () => {
    setToken('tok')
    const calls = mockBackend({ ...base, 'GET /conversations/c9/messages': () => ({ json: [] }), 'GET /conversations/c9/files': () => ({ json: [] }),
      'POST /conversations/c9/files': () => ({ status: 422, json: { detail: 'Format non pris en charge : .exe' } }) })
    const { container } = renderApp('/')
    await userEvent.click(await screen.findByText('Ancienne'))
    const input = container.querySelector('input[type=file]') as HTMLInputElement
    await userEvent.upload(input, new File(['x'], 'outil.exe'), { applyAccept: false })
    expect(await screen.findByRole('alert')).toHaveTextContent('« outil.exe » : Format non pris en charge')
    const big = new File(['x'], 'gros.pdf'); Object.defineProperty(big, 'size', { value: 11 * 1024 * 1024 })
    await userEvent.upload(input, big)
    expect(await screen.findByRole('alert')).toHaveTextContent('dépasse 10 Mo')
    expect(calls.filter((c) => c.url.endsWith('/files') && c.method === 'POST').length).toBe(1)  // le fichier trop gros n'est jamais envoyé
    expect(screen.queryByLabelText(/Retirer/)).not.toBeInTheDocument()
  })

  it('rouvre une conversation avec ses fichiers et permet d’en retirer un', async () => {
    setToken('tok')
    const calls = mockBackend({ ...base, 'GET /conversations/c9/messages': () => ({ json: [] }), 'GET /conversations/c9/files': () => ({ json: [file()] }),
      'DELETE /conversations/c9/files/f1': () => ({ status: 204 }) })
    renderApp('/')
    await userEvent.click(await screen.findByText('Ancienne'))
    await userEvent.click(await screen.findByLabelText('Retirer devis.pdf'))
    await waitFor(() => expect(screen.queryByText('devis.pdf')).not.toBeInTheDocument())
    expect(calls.some((c) => c.method === 'DELETE' && c.url.endsWith('/files/f1'))).toBe(true)
  })
})
