import { useState } from 'react'
import { Link } from 'react-router-dom'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ArrowRight, RefreshCw } from 'lucide-react'
import { api } from '../lib/api'
import type { Page, Workflow } from '../types'
import { Card, EmptyState, ErrorBanner, LoadingBlock, PageHeader, Pagination, Segmented, StatusBadge } from '../components/ui'
import { formatDate, formatDuration } from '../lib/format'

type Filter = 'all' | 'waiting_approval' | 'completed' | 'failed' | 'running' | 'cancelled'

export default function WorkflowsPage() {
  const [status, setStatus] = useState<Filter>('all')
  const [page, setPage] = useState(1)

  const query = useQuery({
    queryKey: ['workflows', { status, page }],
    queryFn: async () => {
      const params: Record<string, any> = { page, page_size: 15 }
      if (status !== 'all') params.status = status
      return (await api.get<Page<Workflow>>('/workflows', { params })).data
    },
    placeholderData: keepPreviousData,
    refetchInterval: (q) => ((q.state.data?.items ?? []).some((w) => ['pending', 'running'].includes(w.status)) ? 3000 : false),
  })

  return (
    <div>
      <PageHeader
        eyebrow="Pipeline"
        title="Workflows"
        description="Each import runs a durable, resumable pipeline. Failed steps retry with backoff. Waiting runs resume when every draft is decided."
        actions={<button className="btn-secondary" onClick={() => query.refetch()}><RefreshCw className="h-4 w-4" /> Refresh</button>}
      />

      <div className="mb-4">
        <Segmented
          value={status}
          onChange={(v) => { setStatus(v); setPage(1) }}
          options={[
            { value: 'all', label: 'All' },
            { value: 'waiting_approval', label: 'Waiting approval' },
            { value: 'completed', label: 'Completed' },
            { value: 'failed', label: 'Failed' },
            { value: 'running', label: 'Running' },
            { value: 'cancelled', label: 'Cancelled' },
          ]}
        />
      </div>

      <Card>
        {query.isError && <div className="p-4"><ErrorBanner message="Could not load workflows." /></div>}
        {query.isLoading ? (
          <LoadingBlock />
        ) : (query.data?.items.length ?? 0) === 0 ? (
          <EmptyState title="No workflow runs here" description="Workflows start automatically when you import a CSV." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-sm">
              <thead>
                <tr className="table-head">
                  <th className="px-4 py-3">Run</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Current step</th>
                  <th className="px-4 py-3">Started</th>
                  <th className="px-4 py-3">Duration</th>
                  <th className="px-4 py-3" />
                </tr>
              </thead>
              <tbody>
                {query.data!.items.map((wf) => (
                  <tr key={wf.id} className="table-row">
                    <td className="px-4 py-3">
                      <Link to={`/workflows/${wf.id}`} className="font-mono text-xs font-medium text-navy-800 hover:underline">{wf.id.slice(0, 8)}</Link>
                      <p className="text-xs text-slate-500">{wf.workflow_type}</p>
                    </td>
                    <td className="px-4 py-3"><StatusBadge status={wf.status} /></td>
                    <td className="px-4 py-3 text-slate-600">{wf.current_step ? wf.current_step.replace(/_/g, ' ') : '—'}</td>
                    <td className="px-4 py-3 text-xs text-slate-500">{formatDate(wf.started_at ?? wf.created_at)}</td>
                    <td className="px-4 py-3 text-xs tabular-nums text-slate-600">{formatDuration(wf.duration_ms)}</td>
                    <td className="px-4 py-3 text-right"><Link to={`/workflows/${wf.id}`} className="inline-flex text-slate-400 hover:text-ink" aria-label="Open workflow"><ArrowRight className="h-4 w-4" /></Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {query.data && query.data.total > 0 && <Pagination page={page} pageSize={query.data.page_size} total={query.data.total} onPage={setPage} />}
      </Card>
    </div>
  )
}
