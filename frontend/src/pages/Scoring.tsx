import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BarChart3, CheckCircle2, Plus, RefreshCw, Star, Trash2 } from 'lucide-react'
import { api, errorMessage } from '../lib/api'
import type { ScoringProfile } from '../types'
import { Badge, Button, Card, EmptyState, ErrorBanner, Field, LoadingBlock, Modal, PageHeader } from '../components/ui'
import { formatDate } from '../lib/format'

const WEIGHT_KEYS = ['job_title', 'company_fit', 'industry_fit', 'data_completeness', 'contactability'] as const
const WEIGHT_LABELS: Record<string, string> = {
  job_title: 'Job title seniority',
  company_fit: 'Company size fit',
  industry_fit: 'Industry fit',
  data_completeness: 'Data completeness',
  contactability: 'Contactability',
}
const DEFAULT_WEIGHTS: Record<string, number> = { job_title: 30, company_fit: 20, industry_fit: 20, data_completeness: 15, contactability: 15 }

interface FormState {
  name: string
  description: string
  weights: Record<string, number>
  industries: string
  minEmp: number
  maxEmp: number
  high: number
  medium: number
}

export default function ScoringPage() {
  const queryClient = useQueryClient()
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [form, setForm] = useState<FormState | null>(null)
  const [banner, setBanner] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null)
  const [createOpen, setCreateOpen] = useState(false)
  const [newProfile, setNewProfile] = useState({ name: '', description: '' })

  const profiles = useQuery({
    queryKey: ['scoring-profiles'],
    queryFn: async () => (await api.get<ScoringProfile[]>('/scoring-profiles')).data,
  })

  useEffect(() => {
    if (!profiles.data || profiles.data.length === 0) return
    if (!selectedId || !profiles.data.some((p) => p.id === selectedId)) {
      setSelectedId((profiles.data.find((p) => p.is_default) ?? profiles.data[0]).id)
    }
  }, [profiles.data, selectedId])

  const selected = profiles.data?.find((p) => p.id === selectedId) ?? null

  useEffect(() => {
    if (!selected) return
    setForm({
      name: selected.name,
      description: selected.description,
      weights: Object.fromEntries(WEIGHT_KEYS.map((k) => [k, Number(selected.weights[k] ?? DEFAULT_WEIGHTS[k])])),
      industries: Array.isArray(selected.criteria?.target_industries) ? selected.criteria.target_industries.join(', ') : '',
      minEmp: Number(selected.criteria?.target_employee_min ?? 51),
      maxEmp: Number(selected.criteria?.target_employee_max ?? 500),
      high: Number(selected.criteria?.high_threshold ?? 75),
      medium: Number(selected.criteria?.medium_threshold ?? 55),
    })
  }, [selected?.id, selected?.version]) // eslint-disable-line react-hooks/exhaustive-deps

  function invalidate() {
    queryClient.invalidateQueries({ queryKey: ['scoring-profiles'] })
    queryClient.invalidateQueries({ queryKey: ['leads'] })
    queryClient.invalidateQueries({ queryKey: ['analytics'] })
  }

  const save = useMutation({
    mutationFn: async () => {
      if (!selected || !form) throw new Error('Nothing to save')
      const weights = Object.fromEntries(WEIGHT_KEYS.map((k) => [k, Number(form.weights[k]) || 0]))
      const criteria = {
        ...selected.criteria,
        target_industries: form.industries.split(',').map((s) => s.trim()).filter(Boolean),
        target_employee_min: Number(form.minEmp),
        target_employee_max: Number(form.maxEmp),
        high_threshold: Number(form.high),
        medium_threshold: Number(form.medium),
      }
      return (await api.patch<ScoringProfile>(`/scoring-profiles/${selected.id}`, { name: form.name, description: form.description, weights, criteria })).data
    },
    onSuccess: (p) => {
      setBanner({ tone: 'ok', text: `Saved “${p.name}” as version ${p.version}. Existing scores keep their snapshot until you re-score.` })
      invalidate()
    },
    onError: (err) => setBanner({ tone: 'error', text: errorMessage(err) }),
  })

  const setDefault = useMutation({
    mutationFn: async (id: string) => (await api.post(`/scoring-profiles/${id}/set-default`)).data,
    onSuccess: () => { setBanner({ tone: 'ok', text: 'Default profile updated. New imports and re-scores use it.' }); invalidate() },
    onError: (err) => setBanner({ tone: 'error', text: errorMessage(err) }),
  })

  const remove = useMutation({
    mutationFn: async (id: string) => api.delete(`/scoring-profiles/${id}`),
    onSuccess: () => { setBanner({ tone: 'ok', text: 'Profile deleted. Historical scores keep their profile name.' }); setSelectedId(null); invalidate() },
    onError: (err) => setBanner({ tone: 'error', text: errorMessage(err) }),
  })

  const create = useMutation({
    mutationFn: async () => (await api.post<ScoringProfile>('/scoring-profiles', {
      name: newProfile.name.trim(),
      description: newProfile.description.trim(),
      weights: { ...DEFAULT_WEIGHTS },
      criteria: {
        target_industries: ['SaaS', 'Fintech', 'E-commerce', 'Healthcare', 'Cybersecurity', 'Artificial Intelligence', 'Software'],
        target_employee_min: 51,
        target_employee_max: 500,
        high_threshold: 75,
        medium_threshold: 55,
      },
    })).data,
    onSuccess: (p) => {
      setCreateOpen(false)
      setNewProfile({ name: '', description: '' })
      setSelectedId(p.id)
      setBanner({ tone: 'ok', text: `Created “${p.name}”. Adjust the weights, then re-score your leads.` })
      invalidate()
    },
    onError: (err) => setBanner({ tone: 'error', text: errorMessage(err) }),
  })

  const rescore = useMutation({
    mutationFn: async () => (await api.post('/scoring/rescore', { profile_id: selectedId })).data as { scored: number; profile_version: number },
    onSuccess: (res) => {
      setBanner({ tone: 'ok', text: `Re-scored ${res.scored} leads with the selected profile (v${res.profile_version}).` })
      invalidate()
    },
    onError: (err) => setBanner({ tone: 'error', text: errorMessage(err) }),
  })

  const weightTotal = form ? WEIGHT_KEYS.reduce((sum, k) => sum + (Number(form.weights[k]) || 0), 0) : 0

  if (profiles.isLoading) return <LoadingBlock />
  if (profiles.isError) return <ErrorBanner message="Could not load scoring profiles." />

  return (
    <div>
      <PageHeader
        eyebrow="Setup"
        title="Lead scoring"
        description="Scores are deterministic and fully explainable: each criterion contributes weighted points to a 0–100 total."
        actions={<Button variant="secondary" onClick={() => setCreateOpen(true)}><Plus className="h-4 w-4" /> New profile</Button>}
      />

      {banner && (
        <div className={`mb-4 flex items-start justify-between gap-3 rounded-lg border px-3 py-2 text-sm ${banner.tone === 'ok' ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-red-200 bg-red-50 text-red-800'}`}>
          <span className="flex items-start gap-2">{banner.tone === 'ok' && <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />}{banner.text}</span>
          <button className="text-xs underline" onClick={() => setBanner(null)}>Dismiss</button>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[300px_1fr]">
        <div className="space-y-3">
          {profiles.data?.map((p) => (
            <button
              key={p.id}
              onClick={() => setSelectedId(p.id)}
              className={`block w-full rounded-xl border bg-white p-4 text-left shadow-card transition-colors ${selectedId === p.id ? 'border-navy-500 ring-2 ring-navy-500/15' : 'border-line hover:border-navy-300'}`}
            >
              <div className="flex items-center justify-between gap-2">
                <p className="flex items-center gap-1.5 font-medium text-ink"><BarChart3 className="h-3.5 w-3.5 text-slate-400" />{p.name}</p>
                {p.is_default && <Badge tone="green">Default</Badge>}
              </div>
              <p className="mt-1 line-clamp-2 text-xs text-slate-500">{p.description || 'No description'}</p>
              <p className="mt-2 text-[11px] text-slate-400">v{p.version} · updated {formatDate(p.updated_at)}</p>
            </button>
          ))}
        </div>

        <div>
          {!selected || !form ? (
            <Card><EmptyState title="Select a profile" /></Card>
          ) : (
            <Card className="p-5">
              <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="font-display text-lg text-ink">{selected.name}</h2>
                    <Badge tone="navy">v{selected.version}</Badge>
                    {selected.is_default && <Badge tone="green">Default</Badge>}
                  </div>
                  <p className="text-xs text-slate-500">Updated {formatDate(selected.updated_at)}</p>
                </div>
                <div className="flex flex-wrap gap-2">
                  {!selected.is_default && <Button variant="secondary" loading={setDefault.isPending} onClick={() => setDefault.mutate(selected.id)}><Star className="h-4 w-4" /> Set as default</Button>}
                  {!selected.is_default && <Button variant="ghost" className="text-red-600 hover:bg-red-50 hover:text-red-700" loading={remove.isPending} onClick={() => { if (window.confirm(`Delete profile “${selected.name}”?`)) remove.mutate(selected.id) }}><Trash2 className="h-4 w-4" /> Delete</Button>}
                  <Button variant="secondary" loading={rescore.isPending} onClick={() => rescore.mutate()} title="Re-score every lead with the saved version of this profile"><RefreshCw className="h-4 w-4" /> Re-score all leads</Button>
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Profile name"><input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
                <Field label="Description"><input className="input" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field>
              </div>

              <div className="mt-6">
                <div className="mb-3 flex items-baseline justify-between">
                  <div>
                    <h3 className="font-display text-base text-ink">Weights</h3>
                    <p className="text-xs text-slate-500">Points available per criterion. Total weight: <span className={weightTotal === 100 ? 'font-semibold text-emerald-700' : 'font-semibold text-amber-700'}>{weightTotal}</span> (100 = a perfect lead can score 100).</p>
                  </div>
                </div>
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {WEIGHT_KEYS.map((key) => (
                    <div key={key} className="rounded-lg border border-line bg-paper p-3">
                      <div className="mb-2 flex items-center justify-between gap-2">
                        <span className="text-xs font-medium text-slate-700">{WEIGHT_LABELS[key]}</span>
                        <input
                          type="number"
                          min={0}
                          max={100}
                          className="w-16 rounded-md border border-line bg-white px-2 py-1 text-right text-sm font-semibold tabular-nums text-ink focus:border-navy-500 focus:outline-none"
                          value={form.weights[key]}
                          onChange={(e) => setForm({ ...form, weights: { ...form.weights, [key]: Number(e.target.value) } })}
                        />
                      </div>
                      <input
                        type="range"
                        min={0}
                        max={60}
                        step={1}
                        className="w-full accent-navy-800"
                        value={Math.min(60, Number(form.weights[key]) || 0)}
                        onChange={(e) => setForm({ ...form, weights: { ...form.weights, [key]: Number(e.target.value) } })}
                        aria-label={`${WEIGHT_LABELS[key]} weight`}
                      />
                    </div>
                  ))}
                </div>
              </div>

              <div className="mt-6">
                <h3 className="font-display text-base text-ink">Criteria</h3>
                <p className="text-xs text-slate-500">Rules used inside each scoring criterion.</p>
                <div className="mt-3 space-y-4">
                  <Field label="Target industries" hint="Comma-separated. Case-insensitive. A company outside this list still gets partial credit.">
                    <input className="input" value={form.industries} onChange={(e) => setForm({ ...form, industries: e.target.value })} placeholder="SaaS, Fintech, Healthcare" />
                  </Field>
                  <div className="grid gap-4 sm:grid-cols-4">
                    <Field label="Min employees"><input className="input" type="number" min={1} value={form.minEmp} onChange={(e) => setForm({ ...form, minEmp: Number(e.target.value) })} /></Field>
                    <Field label="Max employees"><input className="input" type="number" min={1} value={form.maxEmp} onChange={(e) => setForm({ ...form, maxEmp: Number(e.target.value) })} /></Field>
                    <Field label="High threshold"><input className="input" type="number" min={1} max={100} value={form.high} onChange={(e) => setForm({ ...form, high: Number(e.target.value) })} /></Field>
                    <Field label="Medium threshold"><input className="input" type="number" min={1} max={100} value={form.medium} onChange={(e) => setForm({ ...form, medium: Number(e.target.value) })} /></Field>
                  </div>
                </div>
              </div>

              <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
                <p className="text-xs text-slate-500">Saving creates a new profile version. Re-score leads to apply it.</p>
                <div className="flex gap-2">
                  <Button loading={save.isPending} disabled={!form.name.trim() || weightTotal <= 0} onClick={() => save.mutate()}>Save profile</Button>
                </div>
              </div>
            </Card>
          )}
        </div>
      </div>

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="New scoring profile"
        footer={<><Button variant="secondary" onClick={() => setCreateOpen(false)}>Cancel</Button><Button loading={create.isPending} disabled={!newProfile.name.trim()} onClick={() => create.mutate()}>Create profile</Button></>}
      >
        <div className="space-y-4">
          <Field label="Name"><input className="input" value={newProfile.name} onChange={(e) => setNewProfile({ ...newProfile, name: e.target.value })} placeholder="Enterprise Fintech ICP" /></Field>
          <Field label="Description"><input className="input" value={newProfile.description} onChange={(e) => setNewProfile({ ...newProfile, description: e.target.value })} placeholder="What is this profile for?" /></Field>
          <p className="text-xs text-slate-500">The new profile starts from the default weights. You can edit everything after creating it.</p>
        </div>
      </Modal>
    </div>
  )
}
