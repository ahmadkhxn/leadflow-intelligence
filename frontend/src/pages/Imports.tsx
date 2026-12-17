import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, CheckCircle2, FileUp, RefreshCw, TriangleAlert } from 'lucide-react'
import { api, errorMessage } from '../lib/api'
import type { Campaign, ImportJob, Page } from '../types'
import { Button, Card, EmptyState, ErrorBanner, Field, LoadingBlock, PageHeader, Pagination, StatusBadge } from '../components/ui'
import { formatDate, formatDateShort } from '../lib/format'

const CSV_COLUMNS = 'company_name, company_website, industry, company_size, country, contact_name, contact_email, job_title, linkedin_url, source'

export default function ImportsPage() {
  const queryClient = useQueryClient()
  const fileRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [campaignId, setCampaignId] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const [result, setResult] = useState<{ jobId: string; workflowId: string } | null>(null)

  const campaigns = useQuery({
    queryKey: ['campaigns', 'all'],
    queryFn: async () => (await api.get<Page<Campaign>>('/campaigns', { params: { page_size: 200 } })).data,
  })
  const imports = useQuery({
    queryKey: ['imports', page],
    queryFn: async () => (await api.get<Page<ImportJob>>('/imports', { params: { page, page_size: 10 } })).data,
  })
  const selected = useQuery({
    queryKey: ['import', selectedId],
    queryFn: async () => (await api.get<ImportJob>(`/imports/${selectedId}`)).data,
    enabled: Boolean(selectedId),
  })

  const upload = useMutation({
    mutationFn: async () => {
      if (!file) throw new Error('Choose a CSV file first.')
      const form = new FormData()
      form.append('file', file)
      if (campaignId) form.append('campaign_id', campaignId)
      return (await api.post('/imports', form)).data as { import_job: ImportJob; workflow_execution_id: string }
    },
    onSuccess: (data) => {
      setResult({ jobId: data.import_job.id, workflowId: data.workflow_execution_id })
      setSelectedId(data.import_job.id)
      setFile(null)
      if (fileRef.current) fileRef.current.value = ''
      queryClient.invalidateQueries({ queryKey: ['imports'] })
      queryClient.invalidateQueries({ queryKey: ['workflows'] })
      queryClient.invalidateQueries({ queryKey: ['analytics'] })
      queryClient.invalidateQueries({ queryKey: ['drafts'] })
    },
  })

  const detail = selected.data ?? (result && selectedId === result.jobId ? null : null)
  const report = detail?.report

  return (
    <div>
      <PageHeader eyebrow="Pipeline" title="Imports" description="Upload a CSV of leads. LeadFlow cleans it, removes duplicates, enriches companies, scores leads and prepares drafts for your review." />

      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="p-5 lg:col-span-2">
          <div className="mb-3 flex items-center gap-2">
            <div className="rounded-lg bg-navy-50 p-2 text-navy-700"><FileUp className="h-4 w-4" /></div>
            <div>
              <h2 className="font-display text-lg text-ink">New import</h2>
              <p className="text-xs text-slate-500">CSV, up to 5,000 rows and 5 MB</p>
            </div>
          </div>
          <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); upload.mutate() }}>
            {upload.isError && <ErrorBanner message={errorMessage(upload.error)} />}
            <div>
              <span className="label mb-1 block">CSV file</span>
              <input
                ref={fileRef}
                type="file"
                accept=".csv,text/csv"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="block w-full cursor-pointer rounded-lg border border-dashed border-slate-300 bg-paper px-3 py-6 text-sm text-slate-600 file:mr-3 file:rounded-md file:border-0 file:bg-navy-900 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-white hover:border-navy-400"
              />
              {file && <p className="mt-1 text-xs text-slate-500">{file.name} · {(file.size / 1024).toFixed(1)} KB</p>}
            </div>
            <Field label="Campaign (optional)" hint="Defaults to your “Default Outbound” campaign.">
              <select className="input" value={campaignId} onChange={(e) => setCampaignId(e.target.value)}>
                <option value="">Default Outbound</option>
                {campaigns.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </Field>
            <Button type="submit" loading={upload.isPending} className="w-full" disabled={!file}><FileUp className="h-4 w-4" /> Upload and run pipeline</Button>
          </form>
          <div className="mt-4 rounded-lg bg-paper p-3 text-xs text-slate-500">
            <p className="mb-1 font-medium text-slate-600">Expected columns</p>
            <p className="font-mono text-[11px] leading-relaxed">{CSV_COLUMNS}</p>
            <p className="mt-1.5">Only <span className="font-medium text-slate-600">company_name</span> is required. Common aliases like “Email”, “Title” or “Website” are recognized automatically. Invalid rows are reported, never saved.</p>
          </div>
        </Card>

        <div className="lg:col-span-3">
          {result && (
            <Card className="mb-4 border-emerald-200 bg-emerald-50/60 p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-start gap-2.5">
                  <CheckCircle2 className="mt-0.5 h-5 w-5 text-emerald-600" />
                  <div>
                    <p className="text-sm font-semibold text-ink">Import accepted. The workflow is running or waiting for your approval.</p>
                    <p className="text-xs text-slate-600">Track every step, retry or approval in the workflow timeline.</p>
                  </div>
                </div>
                <div className="flex gap-2">
                  <Link to={`/workflows/${result.workflowId}`} className="btn-primary">View workflow <ArrowRight className="h-4 w-4" /></Link>
                  <Link to="/drafts" className="btn-secondary">Review drafts</Link>
                </div>
              </div>
            </Card>
          )}

          {detail && (
            <Card className="mb-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-5 py-4">
                <div>
                  <h2 className="font-display text-lg text-ink">{detail.filename}</h2>
                  <p className="text-xs text-slate-500">Import report · {formatDate(detail.created_at)}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Button variant="ghost" className="px-2 py-1.5" onClick={() => selectedId && queryClient.invalidateQueries({ queryKey: ['import', selectedId] })} aria-label="Refresh report"><RefreshCw className="h-4 w-4" /></Button>
                  {detail.workflow_execution_id && <Link to={`/workflows/${detail.workflow_execution_id}`} className="btn-secondary">Open workflow <ArrowRight className="h-4 w-4" /></Link>}
                </div>
              </div>
              <div className="grid grid-cols-2 gap-px bg-line sm:grid-cols-3 lg:grid-cols-6">
                {[
                  ['Rows in file', detail.total_rows],
                  ['Created', detail.created_rows],
                  ['Updated', detail.updated_rows],
                  ['Duplicates', detail.duplicate_rows],
                  ['Invalid', detail.invalid_rows],
                  ['Valid', detail.valid_rows],
                ].map(([label, value]) => (
                  <div key={String(label)} className="bg-white px-4 py-3">
                    <p className="label">{label}</p>
                    <p className="mt-1 font-display text-2xl leading-none text-ink">{value}</p>
                  </div>
                ))}
              </div>
              {report && (
                <div className="space-y-4 px-5 py-4">
                  {report.companies_flagged_for_review > 0 && (
                    <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
                      <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
                      <span>{report.companies_flagged_for_review} company match(es) are similar to existing companies and were flagged for review. They were not merged automatically.</span>
                    </div>
                  )}
                  {Array.isArray(report.invalid_examples) && report.invalid_examples.length > 0 && (
                    <div>
                      <p className="label mb-1.5">Rejected rows</p>
                      <div className="overflow-hidden rounded-lg border border-line">
                        <table className="w-full text-xs">
                          <thead><tr className="table-head"><th className="px-3 py-2">Row</th><th className="px-3 py-2">Company</th><th className="px-3 py-2">Reason</th></tr></thead>
                          <tbody>
                            {report.invalid_examples.map((row: any, i: number) => (
                              <tr key={i} className="border-b border-line/70 last:border-0">
                                <td className="px-3 py-2 tabular-nums text-slate-500">{row.row}</td>
                                <td className="px-3 py-2 text-slate-700">{row.company_name || '—'}</td>
                                <td className="px-3 py-2 text-red-700">{(row.reasons || []).join('; ')}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                  {Array.isArray(report.duplicate_examples) && report.duplicate_examples.length > 0 && (
                    <div>
                      <p className="label mb-1.5">Duplicate rows removed</p>
                      <div className="overflow-hidden rounded-lg border border-line">
                        <table className="w-full text-xs">
                          <thead><tr className="table-head"><th className="px-3 py-2">Row</th><th className="px-3 py-2">Company</th><th className="px-3 py-2">Reason</th><th className="px-3 py-2">Same as row</th></tr></thead>
                          <tbody>
                            {report.duplicate_examples.map((row: any, i: number) => (
                              <tr key={i} className="border-b border-line/70 last:border-0">
                                <td className="px-3 py-2 tabular-nums text-slate-500">{row.row}</td>
                                <td className="px-3 py-2 text-slate-700">{row.company_name || '—'}</td>
                                <td className="px-3 py-2 text-slate-600">{row.reason}</td>
                                <td className="px-3 py-2 tabular-nums text-slate-500">{row.duplicate_of_row ?? '—'}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                  {report.columns_detected && Object.keys(report.columns_detected).length > 0 && (
                    <div>
                      <p className="label mb-1.5">Column mapping</p>
                      <div className="flex flex-wrap gap-1.5">
                        {Object.entries(report.columns_detected).map(([canonical, original]) => (
                          <span key={canonical} className="rounded-md bg-paper px-2 py-1 text-[11px] text-slate-600"><span className="font-medium text-ink">{original as string}</span> → {canonical}</span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </Card>
          )}

          <Card>
            <div className="border-b border-line px-5 py-4">
              <h2 className="font-display text-lg text-ink">Import history</h2>
              <p className="text-xs text-slate-500">Click an import to see its report</p>
            </div>
            {imports.isLoading ? (
              <LoadingBlock />
            ) : (imports.data?.items.length ?? 0) === 0 ? (
              <EmptyState title="No imports yet" description="Upload your first CSV to start the pipeline." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[680px] text-sm">
                  <thead>
                    <tr className="table-head">
                      <th className="px-4 py-3">File</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3">Rows</th>
                      <th className="px-4 py-3">Created / Updated</th>
                      <th className="px-4 py-3">Invalid</th>
                      <th className="px-4 py-3">Date</th>
                    </tr>
                  </thead>
                  <tbody>
                    {imports.data!.items.map((job) => (
                      <tr key={job.id} className="table-row cursor-pointer" onClick={() => setSelectedId(job.id)}>
                        <td className="px-4 py-3 font-medium text-ink">{job.filename}</td>
                        <td className="px-4 py-3"><StatusBadge status={job.status} /></td>
                        <td className="px-4 py-3 tabular-nums text-slate-600">{job.total_rows}</td>
                        <td className="px-4 py-3 tabular-nums text-slate-600">{job.created_rows} / {job.updated_rows}</td>
                        <td className="px-4 py-3 tabular-nums text-slate-600">{job.invalid_rows}</td>
                        <td className="px-4 py-3 text-xs text-slate-500">{formatDateShort(job.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {imports.data && imports.data.total > 0 && <Pagination page={page} pageSize={imports.data.page_size} total={imports.data.total} onPage={setPage} />}
          </Card>
        </div>
      </div>
    </div>
  )
}
