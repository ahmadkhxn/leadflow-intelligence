import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ArrowUpRight, Search } from 'lucide-react'
import { api } from '../lib/api'
import type { Lead, Page } from '../types'
import { Card, EmptyState, ErrorBanner, LoadingBlock, PageHeader, Pagination, PriorityBadge, ScoreBar, Segmented, StatusBadge } from '../components/ui'
import { formatDateShort } from '../lib/format'

type SortKey = 'score' | 'created_at' | 'company' | 'contact'

export default function LeadsPage() {
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [priority, setPriority] = useState('')
  const [needsReview, setNeedsReview] = useState('')
  const [sort, setSort] = useState<SortKey>('score')
  const [order, setOrder] = useState<'asc' | 'desc'>('desc')
  const [page, setPage] = useState(1)

  const query = useQuery({
    queryKey: ['leads', { search, priority, needsReview, sort, order, page }],
    queryFn: async () => {
      const params: Record<string, any> = { page, page_size: 20, sort, order }
      if (search.trim()) params.search = search.trim()
      if (priority) params.priority = priority
      if (needsReview) params.needs_review = needsReview
      return (await api.get<Page<Lead>>('/leads', { params })).data
    },
    placeholderData: keepPreviousData,
  })

  function updateFilter(setter: (value: string) => void) {
    return (value: string) => {
      setter(value)
      setPage(1)
    }
  }

  return (
    <div>
      <PageHeader
        eyebrow="Pipeline"
        title="Leads"
        description="Every lead with its company profile, latest explainable score and draft status."
        actions={<Link to="/imports" className="btn-secondary">Import more leads</Link>}
      />

      <Card>
        <div className="flex flex-col gap-3 border-b border-line p-4 lg:flex-row lg:items-center">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              className="input pl-9"
              placeholder="Search name, email, company or title…"
              value={search}
              onChange={(e) => { setSearch(e.target.value); setPage(1) }}
            />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select className="input w-auto" value={priority} onChange={(e) => updateFilter(setPriority)(e.target.value)} aria-label="Filter by priority">
              <option value="">All priorities</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
            <select className="input w-auto" value={needsReview} onChange={(e) => updateFilter(setNeedsReview)(e.target.value)} aria-label="Filter by review flag">
              <option value="">All review states</option>
              <option value="true">Needs review</option>
              <option value="false">Reviewed</option>
            </select>
            <select className="input w-auto" value={sort} onChange={(e) => { setSort(e.target.value as SortKey); setPage(1) }} aria-label="Sort by">
              <option value="score">Sort: Score</option>
              <option value="created_at">Sort: Newest</option>
              <option value="company">Sort: Company</option>
              <option value="contact">Sort: Contact</option>
            </select>
            <Segmented options={[{ value: 'desc', label: 'Desc' }, { value: 'asc', label: 'Asc' }]} value={order} onChange={(v) => { setOrder(v); setPage(1) }} />
          </div>
        </div>

        {query.isError && <div className="p-4"><ErrorBanner message="Could not load leads." /></div>}
        {query.isLoading ? (
          <LoadingBlock />
        ) : (query.data?.items.length ?? 0) === 0 ? (
          <EmptyState title="No leads match these filters" description="Try a different search, or import a CSV to add leads." action={<Link to="/imports" className="btn-primary">Import leads</Link>} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-sm">
              <thead>
                <tr className="table-head">
                  <th className="px-4 py-3">Contact</th>
                  <th className="px-4 py-3">Company</th>
                  <th className="px-4 py-3">Score</th>
                  <th className="px-4 py-3">Priority</th>
                  <th className="px-4 py-3">Draft</th>
                  <th className="px-4 py-3">Added</th>
                  <th className="px-4 py-3" />
                </tr>
              </thead>
              <tbody>
                {query.data!.items.map((lead) => (
                  <tr key={lead.id} className="table-row cursor-pointer" onClick={() => navigate(`/leads/${lead.id}`)}>
                    <td className="px-4 py-3">
                      <p className="font-medium text-ink">{lead.contact_name || '—'}</p>
                      <p className="text-xs text-slate-500">{lead.job_title || 'No title'}{lead.contact_email ? ` · ${lead.contact_email}` : ''}</p>
                    </td>
                    <td className="px-4 py-3">
                      <p className="flex items-center gap-1.5 font-medium text-ink">
                        {lead.company.name}
                        {lead.needs_review && <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">Review</span>}
                      </p>
                      <p className="text-xs text-slate-500">{[lead.company.industry, lead.company.company_size, lead.company.country].filter(Boolean).join(' · ') || '—'}</p>
                    </td>
                    <td className="px-4 py-3">{lead.latest_score ? <ScoreBar score={lead.latest_score.score} /> : <span className="text-xs text-slate-400">Not scored</span>}</td>
                    <td className="px-4 py-3"><PriorityBadge priority={lead.latest_score?.priority} /></td>
                    <td className="px-4 py-3">{lead.latest_draft_status ? <StatusBadge status={lead.latest_draft_status} /> : <span className="text-xs text-slate-400">—</span>}</td>
                    <td className="px-4 py-3 text-xs text-slate-500">{formatDateShort(lead.created_at)}</td>
                    <td className="px-4 py-3 text-right"><ArrowUpRight className="ml-auto h-4 w-4 text-slate-400" /></td>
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
