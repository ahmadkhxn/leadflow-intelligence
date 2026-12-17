import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, ExternalLink, Pencil, Trash2 } from 'lucide-react'
import { api, errorMessage } from '../lib/api'
import type { LeadDetail } from '../types'
import { Button, Card, ErrorBanner, Field, LoadingBlock, Modal, PageHeader, PriorityBadge, ScoreBar, StatusBadge } from '../components/ui'
import { formatDate, formatDuration, prettyLabel } from '../lib/format'

const BREAKDOWN_ORDER = ['job_title', 'company_fit', 'industry_fit', 'data_completeness', 'contactability']

export default function LeadDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [editOpen, setEditOpen] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)

  const lead = useQuery({
    queryKey: ['lead', id],
    queryFn: async () => (await api.get<LeadDetail>(`/leads/${id}`)).data,
    enabled: Boolean(id),
  })

  const [form, setForm] = useState({ contact_name: '', contact_email: '', job_title: '', linkedin_url: '' })

  function openEdit() {
    if (!lead.data) return
    setForm({
      contact_name: lead.data.contact_name ?? '',
      contact_email: lead.data.contact_email ?? '',
      job_title: lead.data.job_title ?? '',
      linkedin_url: lead.data.linkedin_url ?? '',
    })
    setEditOpen(true)
  }

  const save = useMutation({
    mutationFn: async () => api.patch(`/leads/${id}`, {
      contact_name: form.contact_name,
      contact_email: form.contact_email || null,
      job_title: form.job_title || null,
      linkedin_url: form.linkedin_url || null,
    }),
    onSuccess: () => {
      setEditOpen(false)
      setNotice('Lead updated.')
      queryClient.invalidateQueries({ queryKey: ['lead', id] })
      queryClient.invalidateQueries({ queryKey: ['leads'] })
    },
  })

  const remove = useMutation({
    mutationFn: async () => api.delete(`/leads/${id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['leads'] })
      queryClient.invalidateQueries({ queryKey: ['analytics'] })
      navigate('/leads')
    },
  })

  if (lead.isLoading) return <LoadingBlock />
  if (lead.isError || !lead.data) return <div><ErrorBanner message="Lead not found." /><Link to="/leads" className="btn-secondary mt-4">Back to leads</Link></div>

  const data = lead.data
  const company = data.company
  const score = data.latest_score
  const breakdown = score?.breakdown ?? {}

  return (
    <div>
      <Link to="/leads" className="mb-4 inline-flex items-center gap-1.5 text-sm text-slate-500 hover:text-ink"><ArrowLeft className="h-4 w-4" /> All leads</Link>
      <PageHeader
        eyebrow={company.name}
        title={data.contact_name || 'Unnamed contact'}
        description={[data.job_title, data.contact_email].filter(Boolean).join(' · ') || 'No title or email on record'}
        actions={
          <>
            <Button variant="secondary" onClick={openEdit}><Pencil className="h-4 w-4" /> Edit lead</Button>
            <Button variant="danger" loading={remove.isPending} onClick={() => { if (window.confirm('Delete this lead? Its scores and drafts are removed too.')) remove.mutate() }}><Trash2 className="h-4 w-4" /> Delete</Button>
          </>
        }
      />
      {notice && <div className="mb-4 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{notice}</div>}
      {remove.isError && <div className="mb-4"><ErrorBanner message={errorMessage(remove.error)} /></div>}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Card className="p-5">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h2 className="font-display text-lg text-ink">Score breakdown</h2>
                <p className="text-xs text-slate-500">{score ? `${score.profile_name} · v${score.profile_version} · ${formatDate(score.created_at)}` : 'No score yet'}</p>
              </div>
              {score && (
                <div className="flex items-center gap-3">
                  <PriorityBadge priority={score.priority} />
                  <div className="text-right">
                    <p className="font-display text-3xl leading-none text-ink">{score.score}</p>
                    <p className="text-[11px] text-slate-500">out of 100</p>
                  </div>
                </div>
              )}
            </div>
            {score ? (
              <div className="space-y-3">
                {BREAKDOWN_ORDER.filter((key) => breakdown[key]).map((key) => {
                  const part = breakdown[key] as { ratio: number; weight: number; points: number; reason: string }
                  return (
                    <div key={key}>
                      <div className="mb-1 flex items-baseline justify-between gap-3 text-sm">
                        <span className="font-medium text-ink">{prettyLabel(key)}</span>
                        <span className="shrink-0 text-xs tabular-nums text-slate-500">{part.points} / {part.weight} pts</span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                        <div className="h-full rounded-full bg-navy-700" style={{ width: `${Math.round(part.ratio * 100)}%` }} />
                      </div>
                      <p className="mt-1 text-xs text-slate-500">{part.reason}</p>
                    </div>
                  )
                })}
              </div>
            ) : (
              <p className="text-sm text-slate-500">Run a workflow or re-score to see the score breakdown.</p>
            )}
          </Card>

          <Card>
            <div className="border-b border-line px-5 py-4">
              <h2 className="font-display text-lg text-ink">Email drafts</h2>
              <p className="text-xs text-slate-500">Drafts generated for this lead</p>
            </div>
            {data.drafts.length === 0 ? (
              <p className="px-5 py-6 text-sm text-slate-500">No drafts for this lead yet.</p>
            ) : (
              <div className="divide-y divide-line">
                {data.drafts.map((d) => (
                  <div key={d.id} className="flex items-center justify-between gap-3 px-5 py-3">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-ink">{d.subject}</p>
                      <p className="text-xs text-slate-500">v{d.version} · {formatDate(d.created_at)}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge status={d.status} />
                      <Link to="/drafts" className="btn-ghost px-2 py-1 text-xs">Review</Link>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card>
            <div className="border-b border-line px-5 py-4">
              <h2 className="font-display text-lg text-ink">Enrichment history</h2>
              <p className="text-xs text-slate-500">Each provider call for this company, including failed attempts</p>
            </div>
            {data.enrichment.length === 0 ? (
              <p className="px-5 py-6 text-sm text-slate-500">No enrichment records yet.</p>
            ) : (
              <div className="divide-y divide-line">
                {data.enrichment.map((record) => (
                  <div key={record.id} className="px-5 py-3">
                    <div className="flex items-center justify-between gap-3">
                      <div className="flex items-center gap-2">
                        <StatusBadge status={record.status} />
                        <span className="text-sm font-medium text-ink">{record.provider}</span>
                        <span className="text-xs text-slate-400">({record.provider_type})</span>
                      </div>
                      <span className="text-xs text-slate-500">{formatDate(record.created_at)} · {formatDuration(record.duration_ms)}</span>
                    </div>
                    {record.error && <p className="mt-1 text-xs text-red-700">{record.error}</p>}
                    {record.fields_updated && record.fields_updated.length > 0 && (
                      <p className="mt-1 text-xs text-slate-500">Updated: {record.fields_updated.join(', ')}</p>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>

        <div className="space-y-6">
          <Card className="p-5">
            <h2 className="font-display text-lg text-ink">Company</h2>
            <dl className="mt-3 space-y-2.5 text-sm">
              <div><dt className="label">Name</dt><dd className="mt-0.5 font-medium text-ink">{company.name}{company.needs_review && <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">Needs review</span>}</dd></div>
              {company.website && (
                <div><dt className="label">Website</dt><dd className="mt-0.5"><a className="inline-flex items-center gap-1 text-navy-700 hover:underline" href={company.website} target="_blank" rel="noreferrer">{company.domain || company.website} <ExternalLink className="h-3 w-3" /></a></dd></div>
              )}
              <div><dt className="label">Industry</dt><dd className="mt-0.5 text-slate-700">{company.industry || '—'}</dd></div>
              <div><dt className="label">Size</dt><dd className="mt-0.5 text-slate-700">{company.company_size || '—'}{company.employee_count ? ` · ~${company.employee_count} employees` : ''}</dd></div>
              <div><dt className="label">Country</dt><dd className="mt-0.5 text-slate-700">{company.country || '—'}</dd></div>
            </dl>
            {company.description && <p className="mt-3 border-t border-line pt-3 text-sm leading-relaxed text-slate-600">{company.description}</p>}
          </Card>

          <Card className="p-5">
            <h2 className="font-display text-lg text-ink">Lead details</h2>
            <dl className="mt-3 space-y-2.5 text-sm">
              <div><dt className="label">Source</dt><dd className="mt-0.5 text-slate-700">{data.source || '—'}</dd></div>
              <div><dt className="label">LinkedIn</dt><dd className="mt-0.5 truncate text-slate-700">{data.linkedin_url ? <a className="text-navy-700 hover:underline" href={data.linkedin_url} target="_blank" rel="noreferrer">{data.linkedin_url}</a> : '—'}</dd></div>
              <div><dt className="label">Flags</dt><dd className="mt-0.5">{data.needs_review ? <StatusBadge status="pending_approval" /> : <span className="text-slate-600">No review needed</span>}</dd></div>
            </dl>
            {data.original_data && (
              <details className="mt-4 border-t border-line pt-3">
                <summary className="cursor-pointer text-xs font-medium text-slate-500">Original CSV row</summary>
                <pre className="mt-2 overflow-x-auto rounded-lg bg-paper p-3 text-[11px] text-slate-600">{JSON.stringify(data.original_data, null, 2)}</pre>
              </details>
            )}
          </Card>

          {data.score_history.length > 1 && (
            <Card className="p-5">
              <h2 className="font-display text-lg text-ink">Score history</h2>
              <div className="mt-3 space-y-2">
                {data.score_history.map((s) => (
                  <div key={s.id} className="flex items-center justify-between gap-2 text-sm">
                    <div><p className="font-medium text-ink">{s.profile_name} <span className="text-xs text-slate-400">v{s.profile_version}</span></p><p className="text-xs text-slate-500">{formatDate(s.created_at)}</p></div>
                    <div className="flex items-center gap-2"><ScoreBar score={s.score} /><PriorityBadge priority={s.priority} /></div>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </div>
      </div>

      <Modal
        open={editOpen}
        onClose={() => setEditOpen(false)}
        title="Edit lead"
        footer={<><Button variant="secondary" onClick={() => setEditOpen(false)}>Cancel</Button><Button loading={save.isPending} onClick={() => save.mutate()}>Save changes</Button></>}
      >
        <div className="space-y-4">
          {save.isError && <ErrorBanner message={errorMessage(save.error)} />}
          <Field label="Contact name"><input className="input" value={form.contact_name} onChange={(e) => setForm({ ...form, contact_name: e.target.value })} /></Field>
          <Field label="Email"><input className="input" type="email" value={form.contact_email} onChange={(e) => setForm({ ...form, contact_email: e.target.value })} /></Field>
          <Field label="Job title"><input className="input" value={form.job_title} onChange={(e) => setForm({ ...form, job_title: e.target.value })} /></Field>
          <Field label="LinkedIn URL"><input className="input" value={form.linkedin_url} onChange={(e) => setForm({ ...form, linkedin_url: e.target.value })} /></Field>
        </div>
      </Modal>
    </div>
  )
}
