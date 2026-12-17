import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, CheckCheck, Clock3, Inbox, Save, Send, ShieldCheck, ThumbsDown, TriangleAlert } from 'lucide-react'
import { api, errorMessage } from '../lib/api'
import type { Draft, Page } from '../types'
import { Badge, Button, Card, EmptyState, ErrorBanner, LoadingBlock, PageHeader, Pagination, PriorityBadge, Segmented, StatusBadge } from '../components/ui'
import { formatDate, formatDuration } from '../lib/format'

type StatusFilter = '' | 'pending_approval' | 'approved' | 'rejected' | 'sent' | 'failed' | 'unknown' | 'queued'
const EDITABLE = ['pending_approval', 'approved', 'rejected', 'failed']
const LOCKED = ['queued', 'sending', 'sent', 'unknown']

export default function DraftsPage() {
  const queryClient = useQueryClient()
  const [status, setStatus] = useState<StatusFilter>('pending_approval')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [cta, setCta] = useState('')
  const [banner, setBanner] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null)

  const list = useQuery({
    queryKey: ['drafts', { status, search, page }],
    queryFn: async () => {
      const params: Record<string, any> = { page, page_size: 8 }
      if (status) params.status = status
      if (search.trim()) params.search = search.trim()
      return (await api.get<Page<Draft>>('/drafts', { params })).data
    },
    refetchInterval: 15000,
  })

  const pendingCount = useQuery({
    queryKey: ['drafts', 'pending-count'],
    queryFn: async () => (await api.get('/drafts', { params: { status: 'pending_approval', page_size: 1 } })).data.total as number,
  })

  const detail = useQuery({
    queryKey: ['draft', selectedId],
    queryFn: async () => (await api.get<Draft>(`/drafts/${selectedId}`)).data,
    enabled: Boolean(selectedId),
  })

  // Select the first draft when the list loads and nothing is selected.
  useEffect(() => {
    const items = list.data?.items ?? []
    if (items.length === 0) {
      if (selectedId) setSelectedId(null)
      return
    }
    if (!selectedId || (status && items.every((d) => d.id !== selectedId))) {
      setSelectedId(items[0].id)
    }
  }, [list.data, status]) // eslint-disable-line react-hooks/exhaustive-deps

  // Keep editable fields in sync with the loaded draft.
  useEffect(() => {
    if (detail.data) {
      setSubject(detail.data.subject)
      setBody(detail.data.body)
      setCta(detail.data.cta)
    }
  }, [detail.data?.id, detail.data?.version, detail.data?.updated_at]) // eslint-disable-line react-hooks/exhaustive-deps

  function invalidate(draftId?: string) {
    queryClient.invalidateQueries({ queryKey: ['drafts'] })
    queryClient.invalidateQueries({ queryKey: ['draft', draftId ?? selectedId] })
    queryClient.invalidateQueries({ queryKey: ['analytics'] })
    queryClient.invalidateQueries({ queryKey: ['workflows'] })
    queryClient.invalidateQueries({ queryKey: ['deliveries'] })
  }

  function onError(err: unknown) {
    setBanner({ tone: 'error', text: errorMessage(err) })
  }

  const save = useMutation({
    mutationFn: async () => (await api.patch<Draft>(`/drafts/${selectedId}`, { subject, body, cta })).data,
    onSuccess: (d) => {
      setBanner({ tone: 'ok', text: `Saved as version ${d.version}. The draft is back in “Pending approval”.` })
      invalidate()
      queryClient.setQueryData(['draft', d.id], d)
    },
    onError,
  })

  const approve = useMutation({
    mutationFn: async (id: string) => (await api.post<Draft>(`/drafts/${id}/approve`)).data,
    onSuccess: (d) => {
      setBanner({ tone: 'ok', text: d.status === 'sent' ? 'Approved. All drafts are decided, so the workflow resumed and sent it.' : `Approved version ${d.approved_version}.` })
      invalidate(d.id)
      queryClient.setQueryData(['draft', d.id], d)
    },
    onError,
  })

  const reject = useMutation({
    mutationFn: async (id: string) => (await api.post<Draft>(`/drafts/${id}/reject`, { reason: 'Rejected in review queue' })).data,
    onSuccess: (d) => {
      setBanner({ tone: 'ok', text: 'Draft rejected. It will not be sent.' })
      invalidate(d.id)
      queryClient.setQueryData(['draft', d.id], d)
    },
    onError,
  })

  const send = useMutation({
    mutationFn: async (id: string) => (await api.post<Draft>(`/drafts/${id}/send`)).data,
    onSuccess: (d) => {
      setBanner({ tone: 'ok', text: `Delivery status: ${d.status}.` })
      invalidate(d.id)
      queryClient.setQueryData(['draft', d.id], d)
    },
    onError,
  })

  const bulk = useMutation({
    mutationFn: async () => (await api.post('/drafts/bulk-approve', { all_pending: true })).data as { approved: number; skipped: number; pending_remaining: number },
    onSuccess: (res) => {
      setBanner({ tone: 'ok', text: `Approved ${res.approved} draft(s). ${res.pending_remaining} still pending. Workflows resume automatically.` })
      invalidate()
    },
    onError,
  })

  const draft = detail.data
  const dirty = Boolean(draft && (subject !== draft.subject || body !== draft.body || cta !== draft.cta))
  const editable = Boolean(draft && EDITABLE.includes(draft.status))
  const locked = Boolean(draft && LOCKED.includes(draft.status))

  return (
    <div>
      <PageHeader
        eyebrow="Human in the loop"
        title="Draft review"
        description="Read, edit, approve or reject every email before it can be sent. Edits create a new version and reset approval."
        actions={
          <>
            {pendingCount.data ? <Badge tone="amber"><Clock3 className="h-3 w-3" /> {pendingCount.data} pending</Badge> : null}
            <Button loading={bulk.isPending} disabled={!pendingCount.data} onClick={() => { if (window.confirm(`Approve all ${pendingCount.data} pending drafts? The workflow will then send them through the outbox.`)) bulk.mutate() }}>
              <CheckCheck className="h-4 w-4" /> Approve all pending
            </Button>
          </>
        }
      />

      {banner && (
        <div className={`mb-4 flex items-start justify-between gap-3 rounded-lg border px-3 py-2 text-sm ${banner.tone === 'ok' ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-red-200 bg-red-50 text-red-800'}`}>
          <span className="flex items-start gap-2">{banner.tone === 'error' && <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />}{banner.text}</span>
          <button className="text-xs underline" onClick={() => setBanner(null)}>Dismiss</button>
        </div>
      )}

      <div className="mb-4 flex flex-col gap-2 lg:flex-row lg:items-center lg:justify-between">
        <Segmented
          value={status}
          onChange={(v) => { setStatus(v); setPage(1); setSelectedId(null) }}
          options={[
            { value: 'pending_approval', label: 'Pending' },
            { value: 'approved', label: 'Approved' },
            { value: 'rejected', label: 'Rejected' },
            { value: 'sent', label: 'Sent' },
            { value: 'failed', label: 'Failed' },
            { value: 'unknown', label: 'Unknown' },
            { value: '', label: 'All' },
          ]}
        />
        <input className="input lg:max-w-xs" placeholder="Search subject, name, company…" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1) }} />
      </div>

      <div className="grid gap-5 xl:grid-cols-[380px_1fr]">
        <Card className="flex max-h-[75vh] flex-col overflow-hidden">
          {list.isLoading ? (
            <LoadingBlock />
          ) : list.isError ? (
            <div className="p-4"><ErrorBanner message="Could not load drafts." /></div>
          ) : (list.data?.items.length ?? 0) === 0 ? (
            <EmptyState title="Nothing in this queue" description={status === 'pending_approval' ? 'All drafts are decided. New drafts appear after an import.' : 'Try another status filter.'} />
          ) : (
            <>
              <div className="flex-1 divide-y divide-line overflow-y-auto">
                {list.data!.items.map((d) => (
                  <button key={d.id} onClick={() => setSelectedId(d.id)} className={`block w-full px-4 py-3 text-left transition-colors ${selectedId === d.id ? 'bg-navy-50/70' : 'hover:bg-paper'}`}>
                    <div className="flex items-start justify-between gap-2">
                      <p className="line-clamp-1 text-sm font-medium text-ink">{d.subject}</p>
                      <StatusBadge status={d.status} />
                    </div>
                    <p className="mt-0.5 line-clamp-1 text-xs text-slate-500">{d.lead_name || 'Unknown contact'} · {d.company_name}</p>
                    <div className="mt-1.5 flex items-center gap-2 text-[11px] text-slate-400">
                      <PriorityBadge priority={d.priority} />
                      {d.score !== null && <span>Score {d.score}</span>}
                      <span>v{d.version}</span>
                    </div>
                  </button>
                ))}
              </div>
              {list.data && list.data.total > 0 && <Pagination page={page} pageSize={list.data.page_size} total={list.data.total} onPage={setPage} />}
            </>
          )}
        </Card>

        <div className="min-w-0">
          {!selectedId ? (
            <Card><EmptyState title="Select a draft" description="Pick a draft on the left to review its content, versions and delivery history." /></Card>
          ) : detail.isLoading || !draft ? (
            <Card><LoadingBlock /></Card>
          ) : (
            <Card className="overflow-hidden">
              <div className="flex flex-col gap-3 border-b border-line px-5 py-4 sm:flex-row sm:items-start sm:justify-between">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-display text-lg text-ink">{draft.lead_name || 'Unknown contact'}</h2>
                    <StatusBadge status={draft.status} />
                    <Badge tone="navy">v{draft.version}</Badge>
                    <PriorityBadge priority={draft.priority} />
                  </div>
                  <p className="mt-0.5 text-sm text-slate-500">{draft.lead_title || 'No title'} · {draft.company_name}</p>
                  <p className="text-xs text-slate-500">{draft.lead_email || 'No email address'}</p>
                </div>
                <div className="flex flex-wrap gap-2">
                  {editable && draft.status !== 'approved' && (
                    <Button variant="success" loading={approve.isPending} disabled={dirty} onClick={() => approve.mutate(draft.id)} title={dirty ? 'Save your edits first' : undefined}><Check className="h-4 w-4" /> Approve</Button>
                  )}
                  {editable && (
                    <Button variant="secondary" loading={reject.isPending} onClick={() => reject.mutate(draft.id)}><ThumbsDown className="h-4 w-4" /> Reject</Button>
                  )}
                  {['approved', 'failed'].includes(draft.status) && (
                    <Button loading={send.isPending} onClick={() => send.mutate(draft.id)}><Send className="h-4 w-4" /> {draft.status === 'failed' ? 'Resend' : 'Send now'}</Button>
                  )}
                </div>
              </div>

              {locked && (
                <div className="flex items-center gap-2 border-b border-line bg-paper px-5 py-2.5 text-xs text-slate-600">
                  <ShieldCheck className="h-4 w-4 text-emerald-600" />
                  {draft.status === 'sent' && `Sent ${formatDate(draft.sent_at)} from the approved snapshot (v${draft.approved_version}). The content is locked.`}
                  {draft.status === 'queued' && 'Queued for delivery by the outbox worker. Content is locked.'}
                  {draft.status === 'sending' && 'Delivery is in progress. Content is locked.'}
                  {draft.status === 'unknown' && 'Delivery status is unknown. Check the provider before sending again.'}
                </div>
              )}
              {draft.status === 'approved' && (
                <div className="flex items-start gap-2 border-b border-line bg-sky-50 px-5 py-2.5 text-xs text-sky-900">
                  <Inbox className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>Approved version {draft.approved_version}. If this draft belongs to a paused workflow, approving the last pending draft resumes it and queues the send. You can also send it directly with “Send now”.</span>
                </div>
              )}

              <div className="grid gap-0 lg:grid-cols-5">
                <div className="space-y-4 p-5 lg:col-span-3">
                  {editable ? (
                    <>
                      <label className="block"><span className="label mb-1 block">Subject</span>
                        <input className="input" value={subject} onChange={(e) => setSubject(e.target.value)} maxLength={500} />
                      </label>
                      <label className="block"><span className="label mb-1 block">Body</span>
                        <textarea className="input min-h-[300px] font-[450] leading-relaxed" value={body} onChange={(e) => setBody(e.target.value)} />
                      </label>
                      <label className="block"><span className="label mb-1 block">Call to action</span>
                        <input className="input" value={cta} onChange={(e) => setCta(e.target.value)} maxLength={300} />
                      </label>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-xs text-slate-500">{dirty ? 'Unsaved changes. Saving creates a new version and resets approval.' : 'No unsaved changes.'}</p>
                        <Button variant="secondary" loading={save.isPending} disabled={!dirty || subject.trim().length === 0 || body.trim().length === 0} onClick={() => save.mutate()}><Save className="h-4 w-4" /> Save changes</Button>
                      </div>
                    </>
                  ) : (
                    <div className="space-y-3">
                      <div><p className="label mb-1">Subject</p><p className="text-sm font-medium text-ink">{draft.approved_subject ?? draft.subject}</p></div>
                      <div><p className="label mb-1">Body</p><p className="whitespace-pre-wrap rounded-lg border border-line bg-paper p-4 text-sm leading-relaxed text-slate-700">{draft.approved_body ?? draft.body}</p></div>
                      <div><p className="label mb-1">Call to action</p><p className="text-sm text-slate-700">{draft.approved_cta || draft.cta || '—'}</p></div>
                    </div>
                  )}
                </div>

                <div className="space-y-5 border-t border-line bg-paper/60 p-5 lg:col-span-2 lg:border-l lg:border-t-0">
                  <div>
                    <p className="label mb-2">Generation</p>
                    <dl className="space-y-1.5 text-xs">
                      <div className="flex justify-between gap-2"><dt className="text-slate-500">Method</dt><dd className="font-medium text-ink">{draft.generation_method}</dd></div>
                      <div className="flex justify-between gap-2"><dt className="text-slate-500">Score</dt><dd className="font-medium text-ink">{draft.score ?? '—'} ({draft.priority ?? '—'})</dd></div>
                      <div className="flex justify-between gap-2"><dt className="text-slate-500">Approved version</dt><dd className="font-medium text-ink">{draft.approved_version ?? '—'}</dd></div>
                      <div className="flex justify-between gap-2"><dt className="text-slate-500">Approved at</dt><dd className="text-ink">{formatDate(draft.approved_at)}</dd></div>
                      {draft.rejected_at && <div className="flex justify-between gap-2"><dt className="text-slate-500">Rejected at</dt><dd className="text-ink">{formatDate(draft.rejected_at)}</dd></div>}
                    </dl>
                  </div>

                  <div>
                    <p className="label mb-2">Version history</p>
                    <ol className="space-y-2">
                      {draft.versions.map((v) => (
                        <li key={v.id} className="rounded-lg border border-line bg-white px-3 py-2">
                          <div className="flex items-center justify-between gap-2 text-xs">
                            <span className="font-semibold text-ink">v{v.version} · {v.generation_method}</span>
                            <span className="text-slate-400">{formatDate(v.created_at)}</span>
                          </div>
                          <p className="mt-0.5 line-clamp-1 text-xs text-slate-600">{v.subject}</p>
                          {v.note && <p className="text-[11px] text-slate-400">{v.note}</p>}
                        </li>
                      ))}
                    </ol>
                  </div>

                  <div>
                    <p className="label mb-2">Deliveries</p>
                    {draft.deliveries.length === 0 ? (
                      <p className="text-xs text-slate-500">No delivery attempts yet.</p>
                    ) : (
                      <ul className="space-y-2">
                        {draft.deliveries.map((d) => (
                          <li key={d.id} className="rounded-lg border border-line bg-white px-3 py-2 text-xs">
                            <div className="flex items-center justify-between gap-2"><StatusBadge status={d.status} /><span className="text-slate-400">{d.provider} · attempt {d.attempt}</span></div>
                            <p className="mt-1 text-slate-600">To {d.recipient} · approved v{d.approved_version}</p>
                            {d.provider_message_id && <p className="font-mono text-[11px] text-slate-500">{d.provider_message_id}</p>}
                            {d.error && <p className="mt-0.5 text-red-700">{d.error}</p>}
                            <p className="mt-0.5 text-slate-400">{formatDate(d.created_at)}{d.completed_at ? ` · ${formatDuration(Math.max(0, new Date(d.completed_at).getTime() - new Date(d.created_at).getTime()))}` : ''}</p>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              </div>
            </Card>
          )}
        </div>
      </div>
    </div>
  )
}
