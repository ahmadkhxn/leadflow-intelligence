import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'
import { api } from '../lib/api'
import type { Delivery, Page } from '../types'
import { Card, EmptyState, ErrorBanner, LoadingBlock, PageHeader, Pagination, Segmented, StatusBadge } from '../components/ui'
import { formatDate, formatDuration, shortId } from '../lib/format'

type Filter = '' | 'sent' | 'queued' | 'sending' | 'failed' | 'unknown'

export default function DeliveriesPage() {
  const [status, setStatus] = useState<Filter>('')
  const [page, setPage] = useState(1)

  const query = useQuery({
    queryKey: ['deliveries', { status, page }],
    queryFn: async () => {
      const params: Record<string, any> = { page, page_size: 20 }
      if (status) params.status = status
      return (await api.get<Page<Delivery>>('/deliveries', { params })).data
    },
    placeholderData: keepPreviousData,
    refetchInterval: (q) => ((q.state.data?.items ?? []).some((d) => ['queued', 'sending'].includes(d.status)) ? 3000 : false),
  })

  return (
    <div>
      <PageHeader
        eyebrow="Outreach"
        title="Deliveries"
        description="Every send attempt from the outbox, with provider message IDs. Mock provider is the default, so no real email is delivered."
        actions={<button className="btn-secondary" onClick={() => query.refetch()}><RefreshCw className="h-4 w-4" /> Refresh</button>}
      />

      <div className="mb-4">
        <Segmented
          value={status}
          onChange={(v) => { setStatus(v); setPage(1) }}
          options={[
            { value: '', label: 'All' },
            { value: 'sent', label: 'Sent' },
            { value: 'queued', label: 'Queued' },
            { value: 'sending', label: 'Sending' },
            { value: 'failed', label: 'Failed' },
            { value: 'unknown', label: 'Unknown' },
          ]}
        />
      </div>

      <Card>
        {query.isError && <div className="p-4"><ErrorBanner message="Could not load deliveries." /></div>}
        {query.isLoading ? (
          <LoadingBlock />
        ) : (query.data?.items.length ?? 0) === 0 ? (
          <EmptyState title="No deliveries yet" description="Approve a draft and the outbox worker will deliver it. Delivery records appear here." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[960px] text-sm">
              <thead>
                <tr className="table-head">
                  <th className="px-4 py-3">Recipient</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Provider</th>
                  <th className="px-4 py-3">Message ID</th>
                  <th className="px-4 py-3">Approved v</th>
                  <th className="px-4 py-3">Attempt</th>
                  <th className="px-4 py-3">Draft</th>
                  <th className="px-4 py-3">Created</th>
                </tr>
              </thead>
              <tbody>
                {query.data!.items.map((d) => (
                  <tr key={d.id} className="table-row">
                    <td className="px-4 py-3">
                      <p className="font-medium text-ink">{d.recipient}</p>
                      {d.error && <p className="mt-0.5 max-w-[260px] truncate text-xs text-red-700" title={d.error}>{d.error}</p>}
                    </td>
                    <td className="px-4 py-3"><StatusBadge status={d.status} /></td>
                    <td className="px-4 py-3 text-slate-600">{d.provider}</td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-600">{d.provider_message_id ?? '—'}</td>
                    <td className="px-4 py-3 tabular-nums text-slate-600">v{d.approved_version}</td>
                    <td className="px-4 py-3 tabular-nums text-slate-600">{d.attempt}</td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-500">{shortId(d.draft_id)}</td>
                    <td className="px-4 py-3 text-xs text-slate-500">
                      {formatDate(d.created_at)}
                      {d.completed_at && <span className="block text-slate-400">{formatDuration(Math.max(0, new Date(d.completed_at).getTime() - new Date(d.created_at).getTime()))}</span>}
                    </td>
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
