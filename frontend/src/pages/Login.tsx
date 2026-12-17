import { useState, type FormEvent } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { ArrowRight, CheckCircle2 } from 'lucide-react'
import { useAuth } from '../lib/auth'
import { errorMessage } from '../lib/api'
import { BrandMark } from '../components/Layout'
import { Button, ErrorBanner, Field } from '../components/ui'

export function AuthShell({ children, title, subtitle }: { children: React.ReactNode; title: string; subtitle: string }) {
  return (
    <div className="grid min-h-screen bg-canvas lg:grid-cols-[1.05fr_1fr]">
      <div className="relative hidden flex-col justify-between overflow-hidden bg-navy-950 p-12 text-white lg:flex">
        <div className="absolute -right-24 -top-24 h-96 w-96 rounded-full bg-navy-600/25 blur-3xl" />
        <div className="absolute -bottom-32 -left-16 h-96 w-96 rounded-full bg-amber-400/10 blur-3xl" />
        <div className="relative"><BrandMark dark /></div>
        <div className="relative max-w-lg">
          <p className="mb-4 text-[11px] font-semibold uppercase tracking-[0.2em] text-amber-300/90">GTM intelligence workspace</p>
          <h2 className="font-display text-[42px] leading-[1.08] tracking-tight">Turn a messy lead list into booked calls, with a human on every send.</h2>
          <ul className="mt-8 space-y-3 text-[15px] text-white/70">
            {[
              'Clean, de-duplicated imports from any CSV',
              'Explainable 0–100 lead scores, not a black box',
              'Workflows that retry failures and resume after approval',
              'Every email reviewed and approved before it leaves',
            ].map((item) => (
              <li key={item} className="flex items-start gap-2.5"><CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-amber-300/90" />{item}</li>
            ))}
          </ul>
        </div>
        <p className="relative text-xs text-white/35">FastAPI · PostgreSQL · Redis · Celery · React</p>
      </div>
      <div className="flex items-center justify-center px-5 py-12 sm:px-10">
        <div className="w-full max-w-md">
          <div className="mb-8 lg:hidden"><BrandMark /></div>
          <h1 className="font-display text-[32px] leading-tight tracking-tight text-ink">{title}</h1>
          <p className="mt-1 text-sm text-slate-500">{subtitle}</p>
          <div className="mt-7">{children}</div>
        </div>
      </div>
    </div>
  )
}

export default function LoginPage() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to="/" replace />

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      await login(email.trim(), password)
      navigate('/')
    } catch (err) {
      setError(errorMessage(err, 'Could not sign in'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthShell title="Welcome back" subtitle="Sign in to your LeadFlow workspace.">
      <form onSubmit={onSubmit} className="space-y-4">
        <ErrorBanner message={error} />
        <Field label="Work email">
          <input className="input" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" />
        </Field>
        <Field label="Password">
          <input className="input" type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="••••••••" />
        </Field>
        <Button type="submit" loading={busy} className="w-full">Sign in <ArrowRight className="h-4 w-4" /></Button>
        <p className="text-center text-sm text-slate-500">
          New here? <Link to="/register" className="font-medium text-navy-700 hover:underline">Create an account</Link>
        </p>
      </form>
    </AuthShell>
  )
}
