import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ArrowLeft, CheckCircle2, CircleDashed, Clock, Loader2, PlayCircle, RotateCcw, XCircle } from 'lucide-react'
import { api, errorMessage } from '../lib/api'
import type { Workflow, WorkflowStep } from '../types'
import { Badge, Button, Card, ErrorBanner, LoadingBlock, PageHeader, StatusBadge } from '../components/ui'
import { formatDate, formatDuration, prettyLabel } from '../lib/format'

function StepIcon({ status }: { status: string }) {
  if (status === 'succeeded') return <CheckCircle2 className="h-5 w-5 text-emerald-600" />
  if (status === 'failed') return <XCircle className="h-5 w-5 text-red-600" />
  if (status === 'waiting') return <Clock className="h-5 w-5 text-amber-600" />
  if (status === 'running') return <Loader2 className="h-5 w-5 animate-spin text-sky-600" />
  if (status === 'cancelled') return <XCircle className="h-5 w-5 text-slate-400" />
  return <CircleDashed className="h-5 w-5 text-slate-300" />
}

function renderValue(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (Array.isArray(value)) return value.length === 0 ? 'none' : `${value.length} item(s)`
  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>)
    return entries.length === 0 ? 'none' : entries.map(([k, v]) => `${k}: ${typeof v === 'object' ? (Array.isArray(v) ? `${v.length} item(s)` : '…') : String(v)}`).join(', ')
  }
  return String(value)
}

function StepCard({ step }: { step: WorkflowStep }) {
  const [open, setOpen] = useState(false)
  const output = step.output_metadata ?? {}
  const entries = Object.entries(output).filter(([, v]) => typeof v !== 'object' || v === null)
  const history = step.retry_history ?? []
  return (
    <li className="relative pl-9">
      <span className="absolute left-0 top-0.5 bg-white"><StepIcon status={step.status} /></span>
      <div className="rounded-xl border border-line bg-white p-4 shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[13px] font-semibold text-ink">{step.name}</span>
            <StatusBadge status={step.status} />
            <span className="text-xs text-slate-500">attempt {step.attempt || 0} / {step.max_attempts}</span>
            {history.length > 0 && <Badge tone="amber">{history.length} retry{history.length > 1 ? 's' : ''}</Badge>}
          </div>
          <span className="text-xs tabular-nums text-slate-500">{formatDuration(step.duration_ms)}</span>
        </div>

        {entries.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-xs text-slate-600">
            {entries.map(([key, value]) => (
              <span key={key}><span className="text-slate-400">{prettyLabel(key)}:</span> <span className="font-medium text-ink">{renderValue(value)}</span></span>
            ))}
          </div>
        )}

        {step.error && (
          <div className="mt-3 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>{step.error}</span>
          </div>
        )}

        {history.length > 0 && (
          <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50/70 p-3">
            <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.1em] text-amber-800">Retry history</p>
            <ul className="space-y-1.5">
              {history.map((item, i) => (
                <li key={i} className="text-xs text-amber-900">
                  <span className="font-semibold">Attempt {item.attempt}:</span> {item.error}
                  <span className="ml-2 text-amber-700/70">{formatDate(item.at)}</span>
                  {item.retryable === false && <span className="ml-2 rounded bg-red-100 px-1.5 text-[10px] font-semibold text-red-700">not retryable</span>}
                </li>
              ))}
            </ul>
          </div>
        )}

        {step.output_metadata && Object.keys(step.output_metadata).length > 0 && (
          <div className="mt-3">
            <button onClick={() => setOpen((v) => !v)} className="text-xs font-medium text-navy-700 hover:underline">{open ? 'Hide' : 'Show'} raw output</button>
            {open && <pre className="mt-2 max-h-56 overflow-auto rounded-lg bg-paper p-3 text-[11px] text-slate-600">{JSON.stringify(step.output_metadata, null, 2)}</pre>}
          </div>
        )}
      </div>
    </li>
  )
}

export default function WorkflowDetailPage() {
  const { id } = useParams<{ id: string }>()
  const queryClient = useQueryClient()
  const [actionError, setActionError] = useState<string | null>(null)

  const wf = useQuery({
    queryKey: ['workflow', id],
    queryFn: async () => (await api.get<Workflow>(`/workflows/${id}`)).data,
    enabled: Boolean(id),
    refetchInterval: (q) => (['pending', 'running'].includes(q.state.data?.status ?? '') ? 1500 : false),
  })

  function invalidate() {
    queryClient.invalidateQueries({ queryKey: ['workflow', id] })
    queryClient.invalidateQueries({ queryKey: ['workflows'] })
    queryClient.invalidateQueries({ queryKey: ['drafts'] })
    queryClient.invalidateQueries({ queryKey: ['deliveries'] })
    queryClient.invalidateQueries({ queryKey: ['analytics'] })
  }

  const action = useMutation({
    mutationFn: async (kind: 'retry' | 'cancel' | 'resume') => (await api.post(`/workflows/${id}/${kind}`)).data,
    onSuccess: () => { setActionError(null); invalidate() },
    onError: (err) => setActionError(errorMessage(err)),
  })

  if (wf.isLoading) return <LoadingBlock />
  if (wf.isError || !wf.data) return <div><ErrorBanner message="Workflow not found." /><Link to="/workflows" className="btn-secondary mt-4">Back to workflows</Link></div>

  const data = wf.data
  const steps = data.steps ?? []
  const canCancel = ['pending', 'running', 'waiting_approval'].includes(data.status)
  const canRetry = data.status === 'failed'
  const canResume = data.status === 'waiting_approval'

  return (
    <div>
      <Link to="/workflows" className="mb-4 inline-flex items-center gap-1.5 text-sm text-slate-500 hover:text-ink"><ArrowLeft className="h-4 w-4" /> All workflows</Link>
      <PageHeader
        eyebrow="Workflow run"
        title={`Pipeline ${data.id.slice(0, 8)}`}
        description={`${data.workflow_type} · started ${formatDate(data.started_at ?? data.created_at)} · ${formatDuration(data.duration_ms)}`}
        actions={
          <>
            {canResume && <Button loading={action.isPending} onClick={() => action.mutate('resume')}><PlayCircle className="h-4 w-4" /> Run now</Button>}
            {canRetry && <Button loading={action.isPending} onClick={() => action.mutate('retry')}><RotateCcw className="h-4 w-4" /> Retry failed step</Button>}
            {canCancel && <Button variant="secondary" loading={action.isPending} onClick={() => { if (window.confirm('Cancel this workflow run? Pending steps will not run.')) action.mutate('cancel') }}><XCircle className="h-4 w-4" /> Cancel run</Button>}
          </>
        }
      />

      {actionError && <div className="mb-4"><ErrorBanner message={actionError} /></div>}

      <div className="mb-5 grid gap-4 sm:grid-cols-3">
        <Card className="p-4">
          <p className="label">Status</p>
          <div className="mt-1.5"><StatusBadge status={data.status} /></div>
          {data.error && <p className="mt-2 text-xs text-red-700">{data.error}</p>}
        </Card>
        <Card className="p-4">
          <p className="label">Current step</p>
          <p className="mt-1.5 font-mono text-sm text-ink">{data.current_step ?? '—'}</p>
          {data.status === 'waiting_approval' && <p className="mt-1 text-xs text-amber-700">Waiting for all drafts to be approved or rejected. The run resumes automatically.</p>}
        </Card>
        <Card className="p-4">
          <p className="label">Idempotency key</p>
          <p className="mt-1.5 truncate font-mono text-xs text-slate-600">{data.idempotency_key ?? '—'}</p>
          {data.completed_at && <p className="mt-1 text-xs text-slate-500">Finished {formatDate(data.completed_at)}</p>}
        </Card>
      </div>

      {data.status === 'waiting_approval' && (
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
          <p className="text-sm text-amber-900">This run is paused at <span className="font-mono">wait_for_approval</span>. Review the drafts, then approve or reject them to continue.</p>
          <Link to="/drafts" className="btn-primary">Open draft queue</Link>
        </div>
      )}

      <Card className="p-5">
        <h2 className="mb-4 font-display text-lg text-ink">Step timeline</h2>
        {steps.length === 0 ? (
          <p className="text-sm text-slate-500">No steps have started yet. The worker picks up this run from the queue.</p>
        ) : (
          <ol className="space-y-3">
            {steps.map((step) => <StepCard key={step.id} step={step} />)}
          </ol>
        )}
      </Card>
    </div>
  )
}
