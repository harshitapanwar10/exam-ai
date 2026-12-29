import { createContext, useCallback, useContext, useEffect, useMemo, useState, ReactNode } from 'react'
import { api, setSessionExpiredHandler, tokens } from './api'
import type { User } from './types'

type Ctx = {
  user: User | null; loading: boolean
  login: (identifier: string, password: string, adminOnly?: boolean) => Promise<User>
  completeRegistration: (body: Record<string, any>) => Promise<void>
  logout: () => Promise<void>; logoutAll: () => Promise<void>
  refreshUser: () => Promise<void>; setUser: (u: User) => void
  isStaff: boolean
}
const AuthCtx = createContext<Ctx>(null as any)
export const useAuth = () => useContext(AuthCtx)
const STAFF = ['moderator', 'administrator', 'superuser']

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(tokens.has())

  const refreshUser = useCallback(async () => { setUser(await api<User>('/users/me/')) }, [])

  useEffect(() => {
    setSessionExpiredHandler(() => { setUser(null) })
    if (!tokens.has()) { setLoading(false); return }
    // persistent login: a stored refresh token restores the session after the app is closed and re-opened
    api<User>('/users/me/').then(setUser).catch(() => {}).finally(() => setLoading(false))
  }, [])

  const login = async (identifier: string, password: string, adminOnly = false) => {
    const d = await api<{ access: string; refresh: string; user: User }>('/auth/login/', { body: adminOnly ? { identifier, password, admin_only: true } : { identifier, password }, auth: false })
    tokens.set(d.access, d.refresh); setUser(d.user); return d.user
  }
  const completeRegistration = async (body: Record<string, any>) => {
    await api('/auth/register/', { body, auth: false })
    await login(body.username, body.password)
  }
  const logout = async () => {
    const refresh = tokens.refresh()
    try { if (refresh) await api('/auth/logout/', { body: { refresh } }) } catch { /* token may already be dead */ }
    tokens.clear(); setUser(null)
  }
  const logoutAll = async () => { try { await api('/auth/logout-all/', { method: 'POST' }) } finally { tokens.clear(); setUser(null) } }

  const value = useMemo(() => ({ user, loading, login, completeRegistration, logout, logoutAll, refreshUser, setUser, isStaff: !!user && STAFF.includes(user.role) }), [user, loading, refreshUser])
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>
}
