import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { ArrowRight, Building2, Gauge, MailCheck, Send, Inbox, FileUp } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from '../lib/api'
import type { AnalyticsSummary, Page, Workflow } from '../types'
import { Card, EmptyState, ErrorBanner, LoadingBlock, PageHeader, StatusBadge } from '../components/ui'
import { formatDate, formatDuration } from '../lib/format'

const PRIORITY_COLORS: Record<string, string> = { high: '#059669', medium: '#D97706', low: '#94A3B8' }
const FUNNEL_STAGES: { key: string; label: string }[] = [
  { key: 'leads', label: 'Leads captured' },
  { key: 'enriched', label: 'Enriched' },
  { key: 'scored', label: 'Scored' },
  { key: 'drafted', label: 'Drafted' },
  { key: 'approved', label: 'Approved' },
  { key: 'sent', label: 'Sent' },
]

function StatCard({ label, value, hint, icon: Icon, to }: { label: string; value: string | number; hint?: string; icon: any; to?: string }) {
  const inner = (
    <div className="h-full rounded-xl border border-line bg-white p-5 shadow-card transition-shadow hover:shadow-lift">
      <div className="flex items-start justify-between">
        <p className="label">{label}</p>
        <Icon className="h-4 w-4 text-slate-400" />
      </div>
      <p className="mt-2 font-display text-[32px] leading-none tracking-tight text-ink">{value}</p>
      {hint && <p className="mt-2 text-xs text-slate-500">{hint}</p>}
    </div>
  )
  return to ? <Link to={to}>{inner}</Link> : inner
}

export default function DashboardPage() {
  const summary = useQuery({
    queryKey: ['analytics', 'summary'],
    queryFn: async () => (await api.get<AnalyticsSummary>('/analytics/summary')).data,
    refetchInterval: 20000,
  })
  const workflows = useQuery({
    queryKey: ['workflows', 'recent'],
    queryFn: async () => (await api.get<Page<Workflow>>('/workflows', { params: { page_size: 5 } })).data,
  })

  if (summary.isLoading) return <LoadingBlock />
  if (summary.isError) return <ErrorBanner message="Could not load analytics." />

  const data = summary.data!
  const funnelMax = Math.max(1, ...FUNNEL_STAGES.map((s) => data.funnel[s.key] ?? 0))
  const priority = data.priority_distribution.filter((p) => p.count > 0)
  const pendingDrafts = data.draft_status_counts.find((d) => d.label === 'pending_approval')?.count ?? 0

  return (
    <div>
      <PageHeader
        eyebrow="Overview"
        title="Pipeline at a glance"
        description="From raw CSV to approved outreach. Every number here comes from your live workspace."
        actions={<Link to="/imports" className="btn-primary"><FileUp className="h-4 w-4" /> Import leads</Link>}
      />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Total leads" value={data.total_leads} hint={`${data.total_companies} companies · ${data.enriched_companies} enriched`} icon={Building2} to="/leads" />
        <StatCard label="Average score" value={data.average_score ?? '—'} hint={`${data.unscored_leads} leads not scored yet`} icon={Gauge} />
        <StatCard label="Awaiting approval" value={pendingDrafts} hint="Drafts need a human decision before sending" icon={Inbox} to="/drafts" />
        <StatCard label="Emails sent" value={data.funnel.sent ?? 0} hint="Mock provider · no real email leaves the system" icon={Send} to="/deliveries" />
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-5">
        <Card className="p-5 lg:col-span-3">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="font-display text-lg text-ink">Conversion funnel</h2>
              <p className="text-xs text-slate-500">How leads move through the pipeline</p>
            </div>
            <MailCheck className="h-4 w-4 text-slate-400" />
          </div>
          {data.total_leads === 0 ? (
            <EmptyState title="No leads yet" description="Upload a CSV to start the pipeline." action={<Link to="/imports" className="btn-primary">Import leads</Link>} />
          ) : (
            <div className="space-y-3">
              {FUNNEL_STAGES.map((stage, idx) => {
                const value = data.funnel[stage.key] ?? 0
                return (
                  <div key={stage.key} className="flex items-center gap-3">
                    <span className="w-28 shrink-0 text-xs font-medium text-slate-600">{stage.label}</span>
                    <div className="h-7 flex-1 overflow-hidden rounded-md bg-slate-100">
                      <div
                        className="flex h-full items-center rounded-md px-2 text-[11px] font-semibold text-white transition-all"
                        style={{ width: `${Math.max(4, (value / funnelMax) * 100)}%`, backgroundColor: idx === FUNNEL_STAGES.length - 1 ? '#0B1A2B' : `rgba(26, 58, 96, ${0.35 + idx * 0.11})` }}
                      >
                        {value}
                      </div>
                    </div>
                    <span className="w-10 shrink-0 text-right text-xs tabular-nums text-slate-500">{Math.round((value / Math.max(1, data.total_leads)) * 100)}%</span>
                  </div>
                )
              })}
            </div>
          )}
        </Card>

        <Card className="p-5 lg:col-span-2">
          <h2 className="font-display text-lg text-ink">Priority mix</h2>
          <p className="text-xs text-slate-500">Leads by latest priority band</p>
          {priority.length === 0 ? (
            <EmptyState title="No scores yet" />
          ) : (
            <div className="mt-2 flex items-center gap-4">
              <div className="h-44 w-44 shrink-0">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie data={priority} dataKey="count" nameKey="label" innerRadius={44} outerRadius={70} paddingAngle={2} stroke="none">
                      {priority.map((entry) => <Cell key={entry.label} fill={PRIORITY_COLORS[entry.label] ?? '#94A3B8'} />)}
                    </Pie>
                    <Tooltip />
                  </PieChart>
                </ResponsiveContainer>
              </div>
              <div className="space-y-2.5">
                {priority.map((p) => (
                  <div key={p.label} className="flex items-center gap-2 text-sm">
                    <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: PRIORITY_COLORS[p.label] ?? '#94A3B8' }} />
                    <span className="capitalize text-slate-600">{p.label}</span>
                    <span className="ml-auto font-semibold tabular-nums text-ink">{p.count}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </Card>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card className="p-5">
          <h2 className="font-display text-lg text-ink">Score distribution</h2>
          <p className="text-xs text-slate-500">Latest score per lead</p>
          <div className="mt-4 h-48">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.score_histogram} margin={{ top: 4, right: 4, left: -24, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#E2E4DE" />
                <XAxis dataKey="label" tick={{ fontSize: 11, fill: '#64748B' }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: '#64748B' }} axisLine={false} tickLine={false} allowDecimals={false} />
                <Tooltip cursor={{ fill: 'rgba(11,26,43,0.04)' }} />
                <Bar dataKey="count" fill="#1A3A60" radius={[4, 4, 0, 0]} maxBarSize={36} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card className="p-5">
          <h2 className="font-display text-lg text-ink">Top industries</h2>
          <p className="text-xs text-slate-500">Leads per company industry</p>
          {data.industry_distribution.length === 0 ? (
            <EmptyState title="No companies yet" />
          ) : (
            <div className="mt-4 h-48">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data.industry_distribution} layout="vertical" margin={{ top: 0, right: 12, left: 8, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#E2E4DE" />
                  <XAxis type="number" tick={{ fontSize: 11, fill: '#64748B' }} axisLine={false} tickLine={false} allowDecimals={false} />
                  <YAxis type="category" dataKey="label" width={104} tick={{ fontSize: 11, fill: '#334155' }} axisLine={false} tickLine={false} />
                  <Tooltip cursor={{ fill: 'rgba(11,26,43,0.04)' }} />
                  <Bar dataKey="count" fill="#3A6596" radius={[0, 4, 4, 0]} maxBarSize={16} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>

        <Card className="p-5">
          <h2 className="font-display text-lg text-ink">Recent workflow runs</h2>
          <p className="text-xs text-slate-500">Latest pipeline executions</p>
          {workflows.isLoading ? (
            <LoadingBlock />
          ) : (workflows.data?.items.length ?? 0) === 0 ? (
            <EmptyState title="No workflow runs yet" description="They start when you import a CSV." />
          ) : (
            <div className="mt-3 divide-y divide-line">
              {workflows.data!.items.map((wf) => (
                <Link key={wf.id} to={`/workflows/${wf.id}`} className="flex items-center justify-between gap-2 py-2.5 text-sm hover:bg-paper">
                  <div className="min-w-0">
                    <p className="truncate font-medium text-ink">Run {wf.id.slice(0, 8)}</p>
                    <p className="text-xs text-slate-500">{formatDate(wf.created_at)} · {formatDuration(wf.duration_ms)}</p>
                  </div>
                  <div className="flex items-center gap-2"><StatusBadge status={wf.status} /><ArrowRight className="h-3.5 w-3.5 text-slate-400" /></div>
                </Link>
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  )
}
