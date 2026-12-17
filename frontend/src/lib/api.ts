import axios, { AxiosError } from 'axios'
import type { Tokens } from '../types'

const ACCESS_KEY = 'lf_access'
const REFRESH_KEY = 'lf_refresh'

// In local development the API is proxied at /api/v1. On a live deploy (for example a Render static site),
// set VITE_API_BASE_URL=https://your-api-host/api/v1 at build time.
const API_BASE = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(/\/+$/, '')

export const api = axios.create({ baseURL: API_BASE, timeout: 300000 })

export function saveTokens(tokens: Tokens) {
  localStorage.setItem(ACCESS_KEY, tokens.access_token)
  localStorage.setItem(REFRESH_KEY, tokens.refresh_token)
}

export function clearTokens() {
  localStorage.removeItem(ACCESS_KEY)
  localStorage.removeItem(REFRESH_KEY)
}

export function hasToken(): boolean {
  return Boolean(localStorage.getItem(ACCESS_KEY))
}

api.interceptors.request.use((config) => {
  const token = localStorage.getItem(ACCESS_KEY)
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

let refreshPromise: Promise<string | null> | null = null

async function refreshAccessToken(): Promise<string | null> {
  const refresh = localStorage.getItem(REFRESH_KEY)
  if (!refresh) return null
  try {
    const res = await axios.post(`${API_BASE}/auth/refresh`, { refresh_token: refresh })
    saveTokens(res.data.tokens)
    return res.data.tokens.access_token as string
  } catch {
    return null
  }
}

api.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const original = error.config as (typeof error.config & { _retry?: boolean }) | undefined
    if (error.response?.status === 401 && original && !original._retry && !original.url?.includes('/auth/')) {
      original._retry = true
      refreshPromise = refreshPromise ?? refreshAccessToken().finally(() => { refreshPromise = null })
      const token = await refreshPromise
      if (token) {
        original.headers = original.headers ?? {}
        ;(original.headers as Record<string, string>).Authorization = `Bearer ${token}`
        return api(original)
      }
      clearTokens()
      window.dispatchEvent(new Event('lf:logout'))
    }
    return Promise.reject(error)
  },
)

export function errorMessage(error: unknown, fallback = 'Something went wrong'): string {
  if (axios.isAxiosError(error)) {
    const data = error.response?.data as { error?: { message?: string; details?: unknown } } | undefined
    const message = data?.error?.message
    if (message) {
      const details = data?.error?.details
      if (Array.isArray(details) && details.length > 0 && typeof details[0] === 'object') {
        const first = details[0] as { message?: string; field?: string }
        return `${message}${first.field ? ` (${first.field})` : ''}: ${first.message ?? ''}`.trim()
      }
      return message
    }
    if (error.code === 'ECONNABORTED') return 'The request took too long and was stopped.'
    if (!error.response) return 'Cannot reach the API server. Is it running?'
  }
  return fallback
}
