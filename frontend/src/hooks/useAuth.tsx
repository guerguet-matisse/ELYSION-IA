import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, getToken, setToken, setUnauthorizedHandler } from '../services/api'
import type { User } from '../types'

interface AuthState {
  user: User | null
  loading: boolean
  login: (tenant: string, email: string, password: string) => Promise<void>
  logout: () => void
  can: (perm: string) => boolean
}
const Ctx = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(!!getToken())

  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null))
    if (getToken()) api.me().then(setUser).catch(() => setToken(null)).finally(() => setLoading(false))
  }, [])

  const login = useCallback(async (tenant: string, email: string, password: string) => {
    const { access_token } = await api.login(tenant, email, password)
    setToken(access_token)
    setUser(await api.me())
  }, [])
  const logout = useCallback(() => { setToken(null); setUser(null) }, [])
  const can = useCallback((p: string) => !!user && (user.permissions.includes('admin:*') || user.permissions.includes(p)), [user])
  const value = useMemo(() => ({ user, loading, login, logout, can }), [user, loading, login, logout, can])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useAuth(): AuthState {
  const v = useContext(Ctx)
  if (!v) throw new Error('useAuth hors AuthProvider')
  return v
}
