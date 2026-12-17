import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { api } from '../lib/api'
import type { AuditLog, Page } from '../types'
import { Badge, Card, EmptyState, ErrorBanner, LoadingBlock, PageHeader, Pagination } from '../components/ui'
import { formatDate, shortId } from '../lib/format'

const ACTION_TONE = (action: string) => {
  if (action.startsWith('auth.')) return 'slate'
  if (action.includes('failed') || action.includes('rejected')) return 'red'
  if (action.includes('sent') || action.includes('completed') || action.includes('approved')) return 'green'
  if (action.includes('retry') || action.includes('resum')) return 'amber'
  return 'navy'
}

export default function AuditLogsPage() {
  const [action, setAction] = useState('')
  const [page, setPage] = useState(1)

  const query = useQuery({
    queryKey: ['audit', { action, page }],
    queryFn: async () => {
      const params: Record<string, any> = { page, page_size: 25 }
      if (action.trim()) params.action = action.trim()
      return (await api.get<Page<AuditLog>>('/audit-logs', { params })).data
    },
    placeholderData: keepPreviousData,
  })

  return (
    <div>
      <PageHeader eyebrow="Setup" title="Audit log" description="A record of important actions in your workspace. Secrets and email bodies are never stored here." />

      <Card>
        <div className="border-b border-line p-4">
          <input
            className="input max-w-sm"
            placeholder="Filter by exact action, e.g. email.sent"
            value={action}
            onChange={(e) => { setAction(e.target.value); setPage(1) }}
          />
        </div>
        {query.isError && <div className="p-4"><ErrorBanner message="Could not load audit logs." /></div>}
        {query.isLoading ? (
          <LoadingBlock />
        ) : (query.data?.items.length ?? 0) === 0 ? (
          <EmptyState title="No audit entries" description="Actions like imports, approvals and sends appear here." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-sm">
              <thead>
                <tr className="table-head">
                  <th className="px-4 py-3">When</th>
                  <th className="px-4 py-3">Action</th>
                  <th className="px-4 py-3">Entity</th>
                  <th className="px-4 py-3">Details</th>
                </tr>
              </thead>
              <tbody>
                {query.data!.items.map((log) => (
                  <tr key={log.id} className="table-row align-top">
                    <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">{formatDate(log.created_at)}</td>
                    <td className="px-4 py-3"><Badge tone={ACTION_TONE(log.action) as any}>{log.action}</Badge></td>
                    <td className="px-4 py-3 text-xs text-slate-600">
                      <span className="font-medium text-ink">{log.entity_type}</span>
                      {log.entity_id && <span className="ml-1 font-mono text-slate-400">{shortId(log.entity_id)}</span>}
                    </td>
                    <td className="px-4 py-3">
                      {log.details && Object.keys(log.details).length > 0 ? (
                        <code className="block max-w-xl whitespace-pre-wrap break-words text-[11px] text-slate-500">{JSON.stringify(log.details)}</code>
                      ) : (
                        <span className="text-xs text-slate-400">—</span>
                      )}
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
