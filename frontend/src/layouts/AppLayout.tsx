import { NavLink, Outlet } from 'react-router-dom'
import { Icon, Logo } from '../components/ui'
import { useAuth } from '../hooks/useAuth'

const link = ({ isActive }: { isActive: boolean }) =>
  `group flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium transition ${isActive
    ? 'bg-white text-zinc-900 shadow-[0_1px_2px_rgba(0,0,0,.06)] ring-1 ring-zinc-200/80 dark:bg-white/10 dark:text-white dark:ring-white/10'
    : 'text-zinc-500 hover:bg-zinc-100/70 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-white/5 dark:hover:text-white'}`

export function AppLayout() {
  const { user, logout, can } = useAuth()
  const initials = (user?.full_name || user?.email || '?').split(/[\s@.]/).filter(Boolean).slice(0, 2).map((x) => x[0]?.toUpperCase()).join('')
  return (
    <div className="flex h-screen">
      <aside className="flex w-60 shrink-0 flex-col border-r border-zinc-200/80 bg-zinc-50/60 px-3 py-4 dark:border-white/10 dark:bg-white/[.02]">
        <div className="mb-6 flex items-center gap-2.5 px-2"><Logo /><div><div className="text-[15px] font-semibold tracking-tight">ELYSION</div><div className="text-[11px] text-zinc-400">IA privée d’entreprise</div></div></div>
        <nav className="flex flex-1 flex-col gap-0.5">
          <NavLink to="/" end className={link}><Icon name="chat" />Assistant</NavLink>
          <NavLink to="/dashboard" className={link}><Icon name="chart" />Tableau de bord</NavLink>
          <NavLink to="/search" className={link}><Icon name="search" />Recherche</NavLink>
          <NavLink to="/documents" className={link}><Icon name="doc" />Documents</NavLink>
          {can('emails:read') && <NavLink to="/emails" className={link}><Icon name="mail" />E-mails</NavLink>}
          {(can('admin:*') || can('admin:users') || can('audit:read')) && <div className="mb-1 mt-5 px-2.5 text-[11px] font-medium uppercase tracking-wider text-zinc-400">Gestion</div>}
          {can('admin:*') && <NavLink to="/admin" className={link}><Icon name="admin" />Administration</NavLink>}
          {(can('admin:users') || can('audit:read')) && <NavLink to="/security" className={link}><Icon name="lock" />Sécurité</NavLink>}
          <NavLink to="/settings" className={link}><Icon name="gear" />Paramètres</NavLink>
        </nav>
        <div className="mt-3 flex items-center gap-2.5 rounded-xl border border-zinc-200/80 bg-white p-2 dark:border-white/10 dark:bg-white/5">
          <div className="flex size-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-violet-500 to-indigo-600 text-xs font-semibold text-white">{initials}</div>
          <div className="min-w-0 flex-1"><div className="truncate text-xs font-medium" title={user?.email}>{user?.full_name || user?.email}</div><div className="truncate text-[11px] text-zinc-400">{user?.roles.join(', ')}</div></div>
          <button onClick={logout} title="Se déconnecter" className="rounded-md p-1.5 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-white/10 dark:hover:text-white"><Icon name="logout" /><span className="sr-only">Se déconnecter</span></button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-y-auto">
        <Outlet />
      </main>
    </div>
  )
}
