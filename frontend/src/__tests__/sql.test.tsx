import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { setToken } from '../services/api'
import { ME, mockBackend, renderApp, stream } from './helpers'

const TABLES = { tables: [
  { name: 'dbo.factures', key: 'id', columns: [{ name: 'id', type: 'INT' }, { name: 'client', type: 'NVARCHAR' }, { name: 'montant', type: 'DECIMAL' }, { name: 'iban', type: 'NVARCHAR' }] },
  { name: 'dbo.salaires', key: 'id', columns: [{ name: 'id', type: 'INT' }, { name: 'salaire', type: 'DECIMAL' }] }] }
const admin = { 'GET /auth/me': () => ({ json: ME }), 'GET /admin/ai/status': () => ({ status: 500, json: {} }), 'GET /admin/health': () => ({ status: 500, json: {} }),
  'GET /data-sources': () => ({ json: [] }), 'GET /indexing-jobs': () => ({ json: [] }) }

describe('base de données SQL', () => {
  it('teste la connexion, propose les tables, exclut les colonnes sensibles et crée la source', async () => {
    setToken('tok')
    const calls = mockBackend({ ...admin, 'POST /data-sources/sql/test': () => ({ json: TABLES }),
      'POST /data-sources/sql': () => ({ status: 201, json: { id: 's1', name: 'ERP', kind: 'sql', config: {}, is_active: true } }) })
    renderApp('/admin')
    const form = await screen.findByRole('form', { name: 'Connexion à la base SQL' })
    await userEvent.type(within(form).getByLabelText('Serveur'), 'srv-erp')
    await userEvent.type(within(form).getByLabelText('Base'), 'erp')
    await userEvent.type(within(form).getByLabelText('Utilisateur SQL'), 'elysion_ro')
    await userEvent.type(within(form).getByLabelText('Mot de passe SQL'), 'Lecture-2026')
    await userEvent.click(within(form).getByText(/Tester la connexion/))
    await userEvent.click(await screen.findByLabelText('Utiliser dbo.factures'))
    const cols = screen.getByLabelText('Colonnes dbo.factures')
    expect(within(cols).getByText('iban').previousSibling).not.toBeChecked()  // sensible : décochée d'office
    expect(within(cols).getByText('montant').previousSibling).toBeChecked()
    const acl = screen.getByLabelText('Accès dbo.factures')
    await userEvent.clear(acl); await userEvent.type(acl, 'role:compta, role:admin')
    await userEvent.type(screen.getByLabelText('Nom de la source SQL'), 'ERP')
    await userEvent.click(screen.getByText('Ajouter la base (1 table)'))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/data-sources/sql'))).toBe(true))
    const body = calls.find((c) => c.method === 'POST' && c.url.endsWith('/data-sources/sql'))!.body as Record<string, unknown>
    expect(calls.find((c) => c.url.endsWith('/sql/test'))!.body).toMatchObject({ dialect: 'mssql', host: 'srv-erp', database: 'erp', username: 'elysion_ro', password: 'Lecture-2026' })
    expect(body).toMatchObject({ name: 'ERP', dialect: 'mssql', password: 'Lecture-2026', max_rows: 20000, allow_external: false,
      tables: [{ name: 'dbo.factures', label: 'Factures', key: 'id', columns: ['id', 'client', 'montant'], acl: ['role:compta', 'role:admin'], index: true, analytics: true }] })
  })

  it('mode Données : envoi « only » et affichage de la requête vérifiée', async () => {
    setToken('tok')
    const src = { n: 1, document_id: 'sql:s1:abc', title: 'Données · Factures', path: 'sql://ERP', position: 0, excerpt: 'n\n2', cited: true,
      kind: 'sql', sql: 'SELECT COUNT(*) AS n FROM factures LIMIT 200', columns: ['n'], rows: [['2']], row_count: 1, ms: 12 }
    const calls = mockBackend({ 'GET /auth/me': () => ({ json: ME }), 'GET /conversations': () => ({ json: [] }),
      'POST /conversations': () => ({ json: { id: 'c1', title: 't', created_at: 'x' } }),
      'POST /conversations/c1/messages/stream': () => stream({ id: 'm1', role: 'assistant', content: 'Il y a 2 factures impayées [1].', sources: [src], created_at: 'x' }) })
    renderApp('/')
    await userEvent.click(await screen.findByRole('radio', { name: 'Données' }))
    await userEvent.type(screen.getByLabelText('Message'), 'Combien de factures impayées ?{Enter}')
    expect(await screen.findByText(/Il y a 2 factures impayées/)).toBeInTheDocument()
    expect(calls.find((c) => c.url.endsWith('/messages/stream'))!.body).toMatchObject({ data: 'only', use_documents: true })
    await userEvent.click(screen.getByText('Données · Factures'))
    const dlg = await screen.findByRole('dialog')
    expect(within(dlg).getByLabelText('Requête SQL')).toHaveTextContent('SELECT COUNT(*) AS n FROM factures LIMIT 200')
    expect(within(within(dlg).getByLabelText('Résultat')).getByText('2')).toBeInTheDocument()
    expect(calls.some((c) => c.url.includes('/documents/sql:'))).toBe(false)  // pas d'appel « document » pour une requête
  })
})
