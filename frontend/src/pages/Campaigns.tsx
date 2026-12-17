import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Megaphone, Pencil, Plus, Trash2 } from 'lucide-react'
import { api, errorMessage } from '../lib/api'
import type { Campaign, Page } from '../types'
import { Badge, Button, Card, EmptyState, ErrorBanner, Field, LoadingBlock, Modal, PageHeader } from '../components/ui'
import { formatDateShort } from '../lib/format'

const EMPTY = { name: '', objective: '', tone: 'professional', email_length: 'medium', sender_name: '', sender_title: '' }

export default function CampaignsPage() {
  const queryClient = useQueryClient()
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<Campaign | null>(null)
  const [form, setForm] = useState({ ...EMPTY })
  const [error, setError] = useState<string | null>(null)

  const campaigns = useQuery({
    queryKey: ['campaigns'],
    queryFn: async () => (await api.get<Page<Campaign>>('/campaigns', { params: { page_size: 200 } })).data,
  })

  function openCreate() {
    setEditing(null)
    setForm({ ...EMPTY })
    setError(null)
    setModalOpen(true)
  }

  function openEdit(c: Campaign) {
    setEditing(c)
    setForm({ name: c.name, objective: c.objective, tone: c.tone, email_length: c.email_length, sender_name: c.sender_name, sender_title: c.sender_title })
    setError(null)
    setModalOpen(true)
  }

  const save = useMutation({
    mutationFn: async () => {
      if (editing) return (await api.patch(`/campaigns/${editing.id}`, form)).data
      return (await api.post('/campaigns', form)).data
    },
    onSuccess: () => {
      setModalOpen(false)
      queryClient.invalidateQueries({ queryKey: ['campaigns'] })
    },
    onError: (err) => setError(errorMessage(err)),
  })

  const remove = useMutation({
    mutationFn: async (id: string) => api.delete(`/campaigns/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['campaigns'] }),
    onError: (err) => { setError(errorMessage(err)); window.alert(errorMessage(err)) },
  })

  return (
    <div>
      <PageHeader
        eyebrow="Outreach"
        title="Campaigns"
        description="Campaigns define the goal, tone and length of generated drafts. Choose one when you import a CSV; otherwise the default campaign is used."
        actions={<Button onClick={openCreate}><Plus className="h-4 w-4" /> New campaign</Button>}
      />

      <Card>
        {campaigns.isLoading ? (
          <LoadingBlock />
        ) : campaigns.isError ? (
          <div className="p-4"><ErrorBanner message="Could not load campaigns." /></div>
        ) : (campaigns.data?.items.length ?? 0) === 0 ? (
          <EmptyState title="No campaigns yet" description="Create one to control the tone of your outreach." action={<Button onClick={openCreate}>New campaign</Button>} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-sm">
              <thead>
                <tr className="table-head">
                  <th className="px-4 py-3">Campaign</th>
                  <th className="px-4 py-3">Objective</th>
                  <th className="px-4 py-3">Tone</th>
                  <th className="px-4 py-3">Length</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Created</th>
                  <th className="px-4 py-3" />
                </tr>
              </thead>
              <tbody>
                {campaigns.data!.items.map((c) => (
                  <tr key={c.id} className="table-row">
                    <td className="px-4 py-3">
                      <p className="flex items-center gap-2 font-medium text-ink"><Megaphone className="h-3.5 w-3.5 text-slate-400" />{c.name}</p>
                      {(c.sender_name || c.sender_title) && <p className="text-xs text-slate-500">{[c.sender_name, c.sender_title].filter(Boolean).join(' · ')}</p>}
                    </td>
                    <td className="max-w-[280px] px-4 py-3 text-slate-600"><p className="line-clamp-2">{c.objective || '—'}</p></td>
                    <td className="px-4 py-3"><Badge tone="navy">{c.tone}</Badge></td>
                    <td className="px-4 py-3 text-slate-600">{c.email_length}</td>
                    <td className="px-4 py-3"><Badge tone={c.status === 'active' ? 'green' : 'slate'}>{c.status}</Badge></td>
                    <td className="px-4 py-3 text-xs text-slate-500">{formatDateShort(c.created_at)}</td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-1">
                        <button className="btn-ghost px-2 py-1.5" onClick={() => openEdit(c)} aria-label="Edit campaign"><Pencil className="h-3.5 w-3.5" /></button>
                        <button className="btn-ghost px-2 py-1.5 text-red-600 hover:bg-red-50 hover:text-red-700" onClick={() => { if (window.confirm(`Delete campaign “${c.name}”? Campaigns with drafts cannot be deleted.`)) remove.mutate(c.id) }} aria-label="Delete campaign"><Trash2 className="h-3.5 w-3.5" /></button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editing ? 'Edit campaign' : 'New campaign'}
        footer={<><Button variant="secondary" onClick={() => setModalOpen(false)}>Cancel</Button><Button loading={save.isPending} disabled={!form.name.trim()} onClick={() => save.mutate()}>{editing ? 'Save changes' : 'Create campaign'}</Button></>}
      >
        <div className="space-y-4">
          {error && <ErrorBanner message={error} />}
          <Field label="Name"><input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Q1 Founders" /></Field>
          <Field label="Objective" hint="Used inside every generated email."><textarea className="input min-h-[80px]" value={form.objective} onChange={(e) => setForm({ ...form, objective: e.target.value })} placeholder="Book product demos with founders" /></Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Tone">
              <select className="input" value={form.tone} onChange={(e) => setForm({ ...form, tone: e.target.value })}>
                <option value="professional">Professional</option>
                <option value="friendly">Friendly</option>
                <option value="direct">Direct</option>
                <option value="consultative">Consultative</option>
              </select>
            </Field>
            <Field label="Email length">
              <select className="input" value={form.email_length} onChange={(e) => setForm({ ...form, email_length: e.target.value })}>
                <option value="medium">Medium</option>
                <option value="short">Short</option>
              </select>
            </Field>
            <Field label="Sender name" hint="Defaults to your profile."><input className="input" value={form.sender_name} onChange={(e) => setForm({ ...form, sender_name: e.target.value })} /></Field>
            <Field label="Sender title"><input className="input" value={form.sender_title} onChange={(e) => setForm({ ...form, sender_title: e.target.value })} /></Field>
          </div>
        </div>
      </Modal>
    </div>
  )
}
