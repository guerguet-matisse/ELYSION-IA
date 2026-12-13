import { Navigate, Outlet, Route, Routes } from 'react-router-dom'
import { Spinner } from './components/ui'
import { useAuth } from './hooks/useAuth'
import { useTheme } from './hooks/useTheme'
import { AppLayout } from './layouts/AppLayout'
import { Admin } from './pages/Admin'
import { Chat } from './pages/Chat'
import { Dashboard } from './pages/Dashboard'
import { Documents } from './pages/Documents'
import { Emails } from './pages/Emails'
import { Login } from './pages/Login'
import { Search } from './pages/Search'
import { Security } from './pages/Security'
import { Settings } from './pages/Settings'

function RequireAuth() {
  const { user, loading } = useAuth()
  if (loading) return <div className="flex h-screen items-center justify-center"><Spinner label="Chargement…" /></div>
  return user ? <Outlet /> : <Navigate to="/login" replace />
}
function RequireAdmin() {
  const { can } = useAuth()
  return can('admin:*') ? <Outlet /> : <Navigate to="/" replace />
}

export default function App() {
  useTheme()  // applique le thème dès le démarrage
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<RequireAuth />}>
        <Route element={<AppLayout />}>
          <Route index element={<Chat />} />
          <Route path="dashboard" element={<Dashboard />} />
          <Route path="search" element={<Search />} />
          <Route path="documents" element={<Documents />} />
          <Route path="emails" element={<Emails />} />
          <Route path="security" element={<Security />} />
          <Route path="settings" element={<Settings />} />
          <Route element={<RequireAdmin />}><Route path="admin" element={<Admin />} /></Route>
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
