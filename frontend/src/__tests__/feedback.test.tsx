import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { type Call, ME, mockBackend, renderApp } from './helpers'
import { setToken } from '../services/api'

const msgs = (fb: number | null = null) => [
  { id: 'u1', role: 'user', content: 'Budget Orion ?', sources: [], created_at: 'x' },
  { id: 'a1', role: 'assistant', content: 'Le budget est de 85 000 €.', sources: [], created_at: 'y', feedback: fb }]
const base = (fb: number | null = null) => ({ 'GET /auth/me': () => ({ json: ME }), 'GET /conversations': () => ({ json: [{ id: 'c9', title: 'Orion', created_at: 'x' }] }),
  'GET /conversations/c9/messages': () => ({ json: msgs(fb) }), 'GET /conversations/c9/files': () => ({ json: [] }),
  'PUT /conversations/c9/messages/a1/feedback': () => ({ status: 204 }) })
const puts = (calls: Call[]) => calls.filter((c) => c.method === 'PUT').map((c) => c.body)

describe('avis sur les réponses', () => {
  it('👍 puis annulation ; état restauré à la réouverture', async () => {
    setToken('tok')
    const calls = mockBackend(base())
    renderApp('/')
    await userEvent.click(await screen.findByText('Orion'))
    const up = await screen.findByLabelText('Réponse utile')
    expect(screen.getAllByLabelText('Réponse utile')).toHaveLength(1)  // seulement sur la réponse de l'assistant
    await userEvent.click(up)
    await waitFor(() => expect(up).toHaveAttribute('aria-pressed', 'true'))
    await userEvent.click(up)
    await waitFor(() => expect(up).toHaveAttribute('aria-pressed', 'false'))
    expect(puts(calls)).toEqual([{ rating: 1, comment: '' }, { rating: 0, comment: '' }])
  })

  it('👎 demande un commentaire facultatif, envoyé à l’API', async () => {
    setToken('tok')
    const calls = mockBackend(base(1))
    renderApp('/')
    await userEvent.click(await screen.findByText('Orion'))
    expect(await screen.findByLabelText('Réponse utile')).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByLabelText('Réponse à améliorer'))
    await userEvent.type(await screen.findByLabelText(/Qu’est-ce qui n’allait pas/), 'Mauvais montant')
    await userEvent.click(screen.getByText('Envoyer'))
    expect(await screen.findByText('Merci pour votre retour')).toBeInTheDocument()
    expect(puts(calls)).toEqual([{ rating: -1, comment: '' }, { rating: -1, comment: 'Mauvais montant' }])
    expect(screen.getByLabelText('Réponse à améliorer')).toHaveAttribute('aria-pressed', 'true')
  })
})
