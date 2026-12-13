import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { ME, mockBackend, renderApp, stream } from './helpers'
import { getToken, setToken } from '../services/api'

describe('connexion', () => {
  it('redirige vers /login sans jeton, connecte, puis affiche l’assistant', async () => {
    const calls = mockBackend({
      'POST /auth/login': () => ({ json: { access_token: 'tok' } }),
      'GET /auth/me': () => ({ json: ME }),
      'GET /conversations': () => ({ json: [] }),
    })
    renderApp('/')
    await userEvent.type(await screen.findByLabelText(/Entreprise/), 'Acme')
    await userEvent.type(screen.getByLabelText(/E-mail/), 'a@acme.fr')
    await userEvent.type(screen.getByLabelText(/Mot de passe/), 'S3cret!pass')
    await userEvent.click(screen.getByRole('button', { name: 'Se connecter' }))
    expect(await screen.findByText('Nouvelle conversation', { exact: false })).toBeInTheDocument()
    expect(calls.find((c) => c.url.endsWith('/auth/login'))!.body).toEqual({ tenant: 'Acme', email: 'a@acme.fr', password: 'S3cret!pass' })
    expect(getToken()).toBe('tok')  // en mémoire, jamais dans le stockage du navigateur
    expect(sessionStorage.length).toBe(0)
    expect(Object.keys(localStorage).filter((k) => /token/i.test(k))).toEqual([])
  })

  it('affiche l’erreur serveur en cas d’identifiants invalides', async () => {
    mockBackend({ 'POST /auth/login': () => ({ status: 401, json: { detail: 'Identifiants invalides' } }) })
    renderApp('/login')
    await userEvent.type(await screen.findByLabelText(/Entreprise/), 'Acme')
    await userEvent.type(screen.getByLabelText(/E-mail/), 'a@acme.fr')
    await userEvent.type(screen.getByLabelText(/Mot de passe/), 'x')
    await userEvent.click(screen.getByRole('button', { name: 'Se connecter' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Identifiants invalides')
  })
})

describe('assistant', () => {
  const answer = { id: 'm2', role: 'assistant', content: 'Le contrat est signé [1].', created_at: 'x',
    sources: [{ n: 1, document_id: 'd1', title: 'contrat_dupont', path: 'contrat_dupont.txt', position: 0, excerpt: 'Contrat Dupont signé en 2025', cited: true },
              { n: 2, document_id: 'd2', title: 'facture', path: 'facture.txt', position: 0, excerpt: 'Facture septembre', cited: false }] }

  it('crée la conversation, envoie, affiche réponse + sources et ouvre le document', async () => {
    setToken('tok')
    const calls = mockBackend({
      'GET /auth/me': () => ({ json: ME }),
      'GET /conversations': () => ({ json: [] }),
      'POST /conversations': () => ({ status: 201, json: { id: 'c1', title: 'Nouvelle conversation', created_at: 'x' } }),
      'POST /conversations/c1/messages/stream': () => stream(answer),
      'GET /documents/d1/chunks': () => ({ json: [{ position: 0, content: 'Contrat Dupont signé en 2025. Clause confidentielle.' }] }),
    })
    renderApp('/')
    await userEvent.type(await screen.findByLabelText('Message'), 'Où est le contrat Dupont ?{Enter}')
    expect(await screen.findByText(/Le contrat est signé/)).toBeInTheDocument()
    expect(calls.find((c) => c.url.endsWith('/messages/stream'))!.body).toEqual({ content: 'Où est le contrat Dupont ?', use_documents: true, general_fallback: true, data: 'auto', local: true })
    expect(screen.getByText('non cité')).toBeInTheDocument()
    await userEvent.click(screen.getByText('contrat_dupont'))
    const dlg = await screen.findByRole('dialog')
    expect(within(dlg).getByText(/Clause confidentielle/)).toBeInTheDocument()
  })

  it('erreur 503 : message affiché, texte restauré, aucun message fantôme', async () => {
    setToken('tok')
    mockBackend({
      'GET /auth/me': () => ({ json: ME }),
      'GET /conversations': () => ({ json: [{ id: 'c1', title: 'Conv', created_at: 'x' }] }),
      'GET /conversations/c1/messages': () => ({ json: [] }),
      'POST /conversations/c1/messages/stream': () => ({ status: 503, json: { detail: 'Moteur IA indisponible' } }),
    })
    renderApp('/')
    await userEvent.click(await screen.findByText('Conv'))
    await userEvent.type(screen.getByLabelText('Message'), 'Bonjour{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('Moteur IA indisponible')
    expect(screen.getByLabelText('Message')).toHaveValue('Bonjour')
    expect(screen.queryByText('Bonjour', { selector: 'div' })).not.toBeInTheDocument()
  })

  it('mode Général : use_documents=false', async () => {
    setToken('tok')
    const calls = mockBackend({
      'GET /auth/me': () => ({ json: ME }), 'GET /conversations': () => ({ json: [] }),
      'POST /conversations': () => ({ json: { id: 'c1', title: 't', created_at: 'x' } }),
      'POST /conversations/c1/messages/stream': () => stream({ ...answer, sources: [] }),
    })
    renderApp('/')
    await userEvent.click(await screen.findByRole('radio', { name: 'Général' }))
    await userEvent.type(screen.getByLabelText('Message'), 'salut{Enter}')
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/messages/stream'))).toBe(true))
    expect(calls.find((c) => c.url.endsWith('/messages/stream'))!.body).toMatchObject({ use_documents: false, general_fallback: false, data: 'off' })
  })
})

describe('droits', () => {
  it('un employé ne voit pas Administration et /admin le redirige', async () => {
    setToken('tok')
    mockBackend({ 'GET /auth/me': () => ({ json: { ...ME, roles: ['employe'], permissions: ['docs:read'] } }), 'GET /conversations': () => ({ json: [] }) })
    renderApp('/admin')
    await screen.findByLabelText('Message')  // redirigé vers l’assistant
    expect(screen.queryByText(/Administration/)).not.toBeInTheDocument()
  })

  it('l’admin voit l’état d’Ollama et peut créer/indexer une source', async () => {
    setToken('tok')
    const calls = mockBackend({
      'GET /auth/me': () => ({ json: ME }),
      'GET /admin/ai/status': () => ({ json: { provider: 'ollama', embedding_provider: 'ollama', deployment_mode: 'onprem', allow_external_ai: false, context_tokens: 4096, reserve_tokens: 1024,
        ollama: { reachable: true, chat_model: 'qwen3-4b-elysion', chat_model_available: true, embed_model: 'bge-m3', embed_model_available: false } } }),
      'GET /data-sources': () => ({ json: [{ id: 's1', name: 'Compta', kind: 'filesystem', is_active: true, config: { root: 'C:/D', acl: ['role:compta'], allow_external: false } }] }),
      'GET /indexing-jobs': () => ({ json: [] }),
      'POST /data-sources/s1/index': () => ({ json: { id: 'j', data_source_id: 's1', status: 'done', stats: {}, error: null, started_at: null, finished_at: null } }),
    })
    renderApp('/admin')
    expect(await screen.findByText('Ollama connecté')).toBeInTheDocument()
    expect(screen.getByText(/embeddings : bge-m3 \(absent/)).toBeInTheDocument()
    await userEvent.click(await screen.findByRole('button', { name: 'Indexer' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/s1/index'))).toBe(true))
  })
})


describe('assistant : accueil, modes et rendu', () => {
  const base = { 'GET /auth/me': () => ({ json: ME }), 'GET /conversations': () => ({ json: [] }) }

  it('accueil avec présentation et suggestion cliquable ; mode Documents strict', async () => {
    setToken('tok')
    const calls = mockBackend({ ...base, 'POST /conversations': () => ({ json: { id: 'c1', title: 't', created_at: 'x' } }),
      'POST /conversations/c1/messages/stream': () => stream({ id: 'm', role: 'assistant', content: 'ok', sources: [], created_at: 'x' }) })
    renderApp('/')
    expect(await screen.findByText(/je suis ELYSION/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('radio', { name: 'Documents' }))
    await userEvent.click(screen.getByText('Trouver une facture'))
    await waitFor(() => expect(calls.find((c) => c.url.endsWith('/messages/stream'))?.body).toEqual({ content: 'Dans quel dossier se trouve la facture de septembre ?', use_documents: true, general_fallback: false, data: 'auto', local: true }))
  })

  it('réponse de culture générale signalée ; citation [n] cliquable ouvre la source', async () => {
    setToken('tok')
    let n = 0
    mockBackend({ ...base, 'POST /conversations': () => ({ json: { id: 'c1', title: 't', created_at: 'x' } }),
      'POST /conversations/c1/messages/stream': () => stream(n++ === 0
        ? { id: 'm1', role: 'assistant', content: "ℹ️ Aucun document de l'entreprise ne correspond : réponse de culture générale, à vérifier.\n\nParis est la **capitale**.", sources: [], created_at: 'x' }
        : { id: 'm2', role: 'assistant', content: 'Voir la procédure [1].\n- étape une\n- étape deux', created_at: 'x',
            sources: [{ n: 1, document_id: 'd1', title: 'procedure', path: 'procedure.txt', position: 0, excerpt: 'x', cited: true }] }),
      'GET /documents/d1/chunks': () => ({ json: [{ position: 0, content: 'Graisser les axes.' }] }) })
    renderApp('/')
    await userEvent.type(await screen.findByLabelText('Message'), 'capitale ?{Enter}')
    expect(await screen.findByText(/Culture générale/)).toBeInTheDocument()
    expect(screen.getByText('capitale', { selector: 'strong' })).toBeInTheDocument()
    expect(screen.queryByText(/ℹ️/)).not.toBeInTheDocument()  // marqueur technique masqué
    await userEvent.type(screen.getByLabelText('Message'), 'procédure ?{Enter}')
    expect(await screen.findByText('étape deux', { selector: 'li' })).toBeInTheDocument()
    await userEvent.click(screen.getByTitle('Source 1'))
    expect(await screen.findByText('Graisser les axes.')).toBeInTheDocument()
  })

  it('le rendu ne fabrique jamais de HTML à partir du texte du modèle', async () => {
    setToken('tok')
    mockBackend({ ...base, 'POST /conversations': () => ({ json: { id: 'c1', title: 't', created_at: 'x' } }),
      'POST /conversations/c1/messages/stream': () => stream({ id: 'm', role: 'assistant', content: '<img src=x onerror="alert(1)"> **ok**', sources: [], created_at: 'x' }) })
    const { container } = renderApp('/')
    await userEvent.type(await screen.findByLabelText('Message'), 'x{Enter}')
    await screen.findByText('ok', { selector: 'strong' })
    expect(container.querySelector('img')).toBeNull()
  })
})


describe('réponse diffusée en temps réel', () => {
  it('affiche le texte au fil de l’eau puis le remplace par la version finale (citations nettoyées, sources)', async () => {
    setToken('tok')
    let release!: () => void
    const gate = new Promise<void>((r) => { release = r })
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      if (url.endsWith('/auth/me')) return new Response(JSON.stringify(ME))
      if (url.endsWith('/conversations') ) return new Response(JSON.stringify(url.includes('POST') ? {} : []))
      if (url.endsWith('/messages/stream')) {
        const enc = new TextEncoder()
        const body = new ReadableStream({ async start(c) {
          c.enqueue(enc.encode('event: delta\ndata: {"t":"Graisser les axes "}\n\n'))
          await gate
          c.enqueue(enc.encode('event: delta\ndata: {"t":"chaque mois [1] [9]."}\n\n'))
          c.enqueue(enc.encode('event: done\ndata: ' + JSON.stringify({ id: 'm1', role: 'assistant', content: 'Graisser les axes chaque mois [1] .', created_at: 'x',
            sources: [{ n: 1, document_id: 'd1', title: 'procedure', path: 'procedure.txt', position: 0, excerpt: 'x', cited: true }] }) + '\n\n'))
          c.close() } })
        return new Response(body, { headers: { 'Content-Type': 'text/event-stream' } })
      }
      return new Response(JSON.stringify({ id: 'c1', title: 't', created_at: 'x' }), { status: 201 })
    }))
    renderApp('/')
    await userEvent.type(await screen.findByLabelText('Message'), 'procédure ?{Enter}')
    expect(await screen.findByText(/Graisser les axes/)).toBeInTheDocument()  // premier morceau affiché avant la fin
    expect(screen.queryByText('procedure')).not.toBeInTheDocument()
    release()
    expect(await screen.findByText('procedure')).toBeInTheDocument()  // sources de la version finale
    expect(screen.queryByText(/\[9\]/)).not.toBeInTheDocument()
  })

  it('erreur pendant la diffusion : message d’erreur, rien de fantôme, texte restauré', async () => {
    setToken('tok')
    mockBackend({ 'GET /auth/me': () => ({ json: ME }), 'GET /conversations': () => ({ json: [] }),
      'POST /conversations': () => ({ json: { id: 'c1', title: 't', created_at: 'x' } }),
      'POST /conversations/c1/messages/stream': () => ({ sse: [['delta', { t: 'Début de rép' }], ['error', { detail: 'Moteur IA indisponible : coupure' }]] }) })
    renderApp('/')
    await userEvent.type(await screen.findByLabelText('Message'), 'question{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('coupure')
    expect(screen.queryByText(/Début de rép/)).not.toBeInTheDocument()
    expect(screen.getByLabelText('Message')).toHaveValue('question')
  })
})

describe('tableau de bord et comparaison', () => {
  const dash = (org: boolean) => ({ me: { conversations: 3, questions_7d: 5, questions_per_day: Array.from({ length: 14 }, (_, i) => ({ day: `2026-12-${String(i + 1).padStart(2, '0')}`, n: i % 3 })) },
    documents: { files: 42, emails: 7, attachments: 2, errors: 1 },
    org: org ? { users: 12, active_users_7d: 4, sources: 2, questions_7d: 30, security_events_7d: 3, ai_errors_7d: 0, failed_jobs: 0, last_index: '2026-12-12T10:00:00Z',
      activity: Array.from({ length: 14 }, (_, i) => ({ day: `2026-12-${String(i + 1).padStart(2, '0')}`, questions: i, searches: 0, logins: 1 })) } : null })

  it('admin : chiffres personnels et entreprise', async () => {
    setToken('tok')
    mockBackend({ 'GET /auth/me': () => ({ json: ME }), 'GET /dashboard': () => ({ json: dash(true) }) })
    renderApp('/dashboard')
    expect(await screen.findByText('42')).toBeInTheDocument()
    expect(screen.getByText('1 en erreur')).toBeInTheDocument()
    expect(screen.getByText('4 / 12')).toBeInTheDocument()
    expect(screen.getByLabelText('Questions par jour')).toBeInTheDocument()
  })

  it('employé : pas de section entreprise', async () => {
    setToken('tok')
    mockBackend({ 'GET /auth/me': () => ({ json: { ...ME, roles: ['e'], permissions: ['chat:use', 'docs:read'] } }), 'GET /dashboard': () => ({ json: dash(false) }) })
    renderApp('/dashboard')
    expect(await screen.findByText('42')).toBeInTheDocument()
    expect(screen.queryByText('Entreprise')).not.toBeInTheDocument()
  })

  it('documents : deux cases cochées → comparaison colorée et résumé des changements', async () => {
    setToken('tok')
    const doc = (id: string, title: string) => ({ id, data_source_id: 's', path: `${title}.txt`, title, mime_type: 't', index_state: 'indexed', meta: {}, source_modified_at: null })
    const res = (summary: string | null) => ({ similarity: 0.9, added: 1, removed: 1, summary, a: { id: 'd1', title: 'v1', path: 'v1.txt' }, b: { id: 'd2', title: 'v2', path: 'v2.txt' },
      blocks: [{ op: 'equal', text: 'Client : Dupont' }, { op: 'del', text: 'Montant : 12 000' }, { op: 'add', text: 'Montant : 15 000' }, { op: 'skip', text: '20 ligne(s) identique(s)' }] })
    const calls = mockBackend({ 'GET /auth/me': () => ({ json: ME }), 'GET /documents': () => ({ json: [doc('d1', 'v1'), doc('d2', 'v2'), doc('d3', 'v3')] }),
      'POST /documents/compare': (b) => ({ json: res(b.summarize ? 'Le **montant** passe à 15 000 €.' : null) }) })
    renderApp('/documents')
    const btn = await screen.findByRole('button', { name: /Comparer/ })
    expect(btn).toBeDisabled()
    await userEvent.click(await screen.findByLabelText('Sélectionner v1')); await userEvent.click(screen.getByLabelText('Sélectionner v3'))
    await userEvent.click(screen.getByLabelText('Sélectionner v2'))  // 2 au maximum : v1 est remplacé
    expect(screen.getByLabelText('Sélectionner v1')).not.toBeChecked()
    await userEvent.click(screen.getByRole('button', { name: 'Comparer (2/2)' }))
    expect(await screen.findByText('Montant : 15 000')).toHaveAttribute('data-op', 'add')
    expect(screen.getByText('Montant : 12 000')).toHaveAttribute('data-op', 'del')
    expect(calls.find((c) => c.url.endsWith('/documents/compare'))!.body).toEqual({ a: 'd3', b: 'd2', summarize: false })
    await userEvent.click(screen.getByRole('button', { name: 'Résumer les changements' }))
    expect(await screen.findByTestId('diff-summary')).toHaveTextContent('Le montant passe à 15 000 €.')
  })
})
