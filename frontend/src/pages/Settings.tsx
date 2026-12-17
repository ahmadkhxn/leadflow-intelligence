import { useEffect, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMutation } from '@tanstack/react-query'
import { CheckCircle2, LogOut } from 'lucide-react'
import { api, errorMessage } from '../lib/api'
import { useAuth } from '../lib/auth'
import { Button, Card, ErrorBanner, Field, PageHeader } from '../components/ui'
import { formatDateShort } from '../lib/format'

export default function SettingsPage() {
  const { user, refreshUser, logout } = useAuth()
  const navigate = useNavigate()
  const [form, setForm] = useState({ full_name: '', sender_name: '', sender_title: '', sender_company: '' })
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    if (user) {
      setForm({
        full_name: user.full_name ?? '',
        sender_name: user.sender_name ?? '',
        sender_title: user.sender_title ?? '',
        sender_company: user.sender_company ?? '',
      })
    }
  }, [user?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const save = useMutation({
    mutationFn: async () => {
      await api.patch('/auth/me', form)
      await refreshUser()
    },
    onSuccess: () => { setSaved(true); setTimeout(() => setSaved(false), 3000) },
  })

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    save.mutate()
  }

  return (
    <div className="max-w-3xl">
      <PageHeader eyebrow="Setup" title="Settings" description="Your profile and the sender identity used in generated email drafts." />

      <Card className="p-5">
        <form onSubmit={onSubmit} className="space-y-4">
          {save.isError && <ErrorBanner message={errorMessage(save.error)} />}
          {saved && (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
              <CheckCircle2 className="h-4 w-4" /> Profile saved.
            </div>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Email" hint="Sign-in email. It cannot be changed here.">
              <input className="input" value={user?.email ?? ''} disabled />
            </Field>
            <Field label="Full name">
              <input className="input" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
            </Field>
            <Field label="Sender name" hint="Shown in the email signature.">
              <input className="input" value={form.sender_name} onChange={(e) => setForm({ ...form, sender_name: e.target.value })} />
            </Field>
            <Field label="Sender title">
              <input className="input" value={form.sender_title} onChange={(e) => setForm({ ...form, sender_title: e.target.value })} />
            </Field>
            <Field label="Company" className="sm:col-span-2">
              <input className="input" value={form.sender_company} onChange={(e) => setForm({ ...form, sender_company: e.target.value })} />
            </Field>
          </div>
          <div className="flex items-center justify-between gap-3 border-t border-line pt-4">
            <p className="text-xs text-slate-500">Member since {formatDateShort(user?.created_at)}</p>
            <Button type="submit" loading={save.isPending}>Save profile</Button>
          </div>
        </form>
      </Card>

      <Card className="mt-5 p-5">
        <h2 className="font-display text-lg text-ink">Session</h2>
        <p className="mt-1 text-sm text-slate-500">Signing out revokes your refresh token on the server and clears this browser.</p>
        <Button variant="secondary" className="mt-3" onClick={async () => { await logout(); navigate('/login') }}><LogOut className="h-4 w-4" /> Sign out</Button>
      </Card>
    </div>
  )
}
