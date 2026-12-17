import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, clearTokens, hasToken, saveTokens } from './api'
import type { User } from '../types'

interface RegisterPayload {
  email: string
  password: string
  full_name?: string
  sender_name?: string
  sender_title?: string
  sender_company?: string
}

interface AuthContextValue {
  user: User | null
  loading: boolean
  login: (email: string, password: string) => Promise<void>
  register: (payload: RegisterPayload) => Promise<void>
  logout: () => Promise<void>
  refreshUser: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (!hasToken()) {
      setLoading(false)
      return
    }
    api.get('/auth/me')
      .then((res) => setUser(res.data))
      .catch(() => {
        clearTokens()
        setUser(null)
      })
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    const onLogout = () => setUser(null)
    window.addEventListener('lf:logout', onLogout)
    return () => window.removeEventListener('lf:logout', onLogout)
  }, [])

  async function login(email: string, password: string) {
    const res = await api.post('/auth/login', { email, password })
    saveTokens(res.data.tokens)
    setUser(res.data.user)
  }

  async function register(payload: RegisterPayload) {
    const res = await api.post('/auth/register', payload)
    saveTokens(res.data.tokens)
    setUser(res.data.user)
  }

  async function logout() {
    const refresh = localStorage.getItem('lf_refresh')
    try {
      if (refresh) await api.post('/auth/logout', { refresh_token: refresh })
    } catch {
      // The local session is cleared even if the server call fails.
    } finally {
      clearTokens()
      setUser(null)
    }
  }

  async function refreshUser() {
    const res = await api.get('/auth/me')
    setUser(res.data)
  }

  return <AuthContext.Provider value={{ user, loading, login, register, logout, refreshUser }}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
