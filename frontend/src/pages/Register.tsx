import { useState, type FormEvent } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import { useAuth } from '../lib/auth'
import { errorMessage } from '../lib/api'
import { AuthShell } from './Login'
import { Button, ErrorBanner, Field } from '../components/ui'

export default function RegisterPage() {
  const { user, register } = useAuth()
  const navigate = useNavigate()
  const [form, setForm] = useState({ full_name: '', email: '', password: '', sender_company: '', sender_title: '' })
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to="/" replace />

  function update(key: keyof typeof form, value: string) {
    setForm((prev) => ({ ...prev, [key]: value }))
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (form.password.length < 8) {
      setError('Password must be at least 8 characters.')
      return
    }
    setError(null)
    setBusy(true)
    try {
      await register({
        email: form.email.trim(),
        password: form.password,
        full_name: form.full_name.trim(),
        sender_name: form.full_name.trim(),
        sender_company: form.sender_company.trim(),
        sender_title: form.sender_title.trim(),
      })
      navigate('/')
    } catch (err) {
      setError(errorMessage(err, 'Could not create the account'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthShell title="Create your workspace" subtitle="Start with a CSV of leads. No credit card, no setup calls.">
      <form onSubmit={onSubmit} className="space-y-4">
        <ErrorBanner message={error} />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Your name" className="sm:col-span-2">
            <input className="input" required value={form.full_name} onChange={(e) => update('full_name', e.target.value)} placeholder="Alex Founder" />
          </Field>
          <Field label="Work email" className="sm:col-span-2">
            <input className="input" type="email" required autoComplete="email" value={form.email} onChange={(e) => update('email', e.target.value)} placeholder="you@company.com" />
          </Field>
          <Field label="Password" hint="At least 8 characters." className="sm:col-span-2">
            <input className="input" type="password" required minLength={8} autoComplete="new-password" value={form.password} onChange={(e) => update('password', e.target.value)} placeholder="••••••••" />
          </Field>
          <Field label="Company">
            <input className="input" value={form.sender_company} onChange={(e) => update('sender_company', e.target.value)} placeholder="Acme Inc" />
          </Field>
          <Field label="Your title">
            <input className="input" value={form.sender_title} onChange={(e) => update('sender_title', e.target.value)} placeholder="Founder" />
          </Field>
        </div>
        <Button type="submit" loading={busy} className="w-full">Create account <ArrowRight className="h-4 w-4" /></Button>
        <p className="text-center text-sm text-slate-500">
          Already have an account? <Link to="/login" className="font-medium text-navy-700 hover:underline">Sign in</Link>
        </p>
      </form>
    </AuthShell>
  )
}
