import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, getToken, refreshSession, setToken, setUnauthorizedHandler } from '../services/api'
import type { LoginResult, User } from '../types'

interface AuthState {
  user: User | null
  loading: boolean
  login: (tenant: string, email: string, password: string) => Promise<LoginResult>
  finish: (access_token: string) => Promise<void>
  logout: () => void
  can: (perm: string) => boolean
}
const Ctx = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null))
    ;(async () => {  // retrouve la session via le cookie de rafraîchissement (rechargement de page)
      try {
        if (!getToken() && !(await refreshSession())) return
        setUser(await api.me())
      } catch { setToken(null) } finally { setLoading(false) }
    })()
  }, [])

  const finish = useCallback(async (access_token: string) => {
    setToken(access_token)
    setUser(await api.me())
  }, [])
  /** Renvoie le résultat : si un second facteur est demandé, la page de connexion affiche l'étape « code ». */
  const login = useCallback(async (tenant: string, email: string, password: string) => {
    const r = await api.login(tenant, email, password)
    if (r.access_token) await finish(r.access_token)
    return r
  }, [finish])
  const logout = useCallback(() => { setUser(null); void api.logout() }, [])
  const can = useCallback((p: string) => !!user && (user.permissions.includes('admin:*') || user.permissions.includes(p)), [user])
  const value = useMemo(() => ({ user, loading, login, finish, logout, can }), [user, loading, login, finish, logout, can])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useAuth(): AuthState {
  const v = useContext(Ctx)
  if (!v) throw new Error('useAuth hors AuthProvider')
  return v
}
