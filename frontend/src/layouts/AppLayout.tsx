import { NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'

const link = ({ isActive }: { isActive: boolean }) =>
  `flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition ${isActive ? 'bg-zinc-100 text-zinc-900 dark:bg-zinc-800 dark:text-white' : 'text-zinc-500 hover:bg-zinc-50 hover:text-zinc-900 dark:hover:bg-zinc-900 dark:hover:text-white'}`

export function AppLayout() {
  const { user, logout, can } = useAuth()
  return (
    <div className="flex h-screen">
      <aside className="flex w-56 shrink-0 flex-col border-r border-zinc-200 p-3 dark:border-zinc-800">
        <div className="mb-4 px-3 pt-1 text-lg font-semibold tracking-tight">ELYSION</div>
        <nav className="flex flex-1 flex-col gap-1">
          <NavLink to="/" end className={link}>💬 Assistant</NavLink>
          <NavLink to="/search" className={link}>🔎 Recherche</NavLink>
          <NavLink to="/documents" className={link}>📄 Documents</NavLink>
          {can('emails:read') && <NavLink to="/emails" className={link}>✉️ E-mails</NavLink>}
          {can('admin:*') && <NavLink to="/admin" className={link}>🛠 Administration</NavLink>}
          {(can('admin:users') || can('audit:read')) && <NavLink to="/security" className={link}>🔐 Sécurité</NavLink>}
          <NavLink to="/settings" className={link}>⚙️ Paramètres</NavLink>
        </nav>
        <div className="border-t border-zinc-200 px-3 pt-3 text-xs text-zinc-500 dark:border-zinc-800">
          <div className="truncate" title={user?.email}>{user?.email}</div>
          <button onClick={logout} className="mt-1 text-indigo-600 hover:underline dark:text-indigo-400">Se déconnecter</button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-y-auto"><Outlet /></main>
    </div>
  )
}
