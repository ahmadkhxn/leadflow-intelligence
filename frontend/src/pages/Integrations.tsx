import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BrainCircuit, CheckCircle2, Database, FlaskConical, Mail, Plug, ShieldAlert, Wrench } from 'lucide-react'
import { api, errorMessage } from '../lib/api'
import type { IntegrationStatus } from '../types'
import { Badge, Button, Card, ErrorBanner, LoadingBlock, PageHeader } from '../components/ui'
import { formatDate } from '../lib/format'

const META: Record<string, { title: string; description: string; icon: any }> = {
  enrichment: { title: 'Company enrichment', description: 'Fills company industry, size, location and description from a domain.', icon: Database },
  llm: { title: 'Email copy generation', description: 'Writes personalized drafts. Falls back to deterministic templates on any error.', icon: BrainCircuit },
  email: { title: 'Email delivery', description: 'Sends approved emails through the outbox. Real sending is blocked by default.', icon: Mail },
}

export default function IntegrationsPage() {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: ['integrations'],
    queryFn: async () => (await api.get<IntegrationStatus[]>('/integrations')).data,
  })
  const test = useMutation({
    mutationFn: async (category: string) => (await api.post<IntegrationStatus>(`/integrations/${category}/test`)).data,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['integrations'] }),
  })

  return (
    <div>
      <PageHeader
        eyebrow="Setup"
        title="Integrations"
        description="LeadFlow ships with safe mock providers so the full pipeline runs offline. Real adapters activate through environment variables."
      />

      {test.isError && <div className="mb-4"><ErrorBanner message={errorMessage(test.error)} /></div>}
      {query.isLoading ? <LoadingBlock /> : query.isError ? <ErrorBanner message="Could not load integration status." /> : (
        <div className="grid gap-5 lg:grid-cols-3">
          {query.data!.map((item) => {
            const meta = META[item.category] ?? { title: item.category, description: '', icon: Plug }
            const Icon = meta.icon
            const isMock = item.mode === 'mock'
            return (
              <Card key={item.category} className="flex flex-col p-5">
                <div className="flex items-start justify-between">
                  <div className="flex items-center gap-3">
                    <div className="rounded-lg bg-navy-50 p-2 text-navy-700"><Icon className="h-5 w-5" /></div>
                    <div>
                      <h2 className="font-display text-lg leading-tight text-ink">{meta.title}</h2>
                      <p className="font-mono text-[11px] text-slate-500">{item.provider}</p>
                    </div>
                  </div>
                  {isMock ? <Badge tone="amber"><FlaskConical className="h-3 w-3" /> Mock</Badge> : <Badge tone="navy"><Wrench className="h-3 w-3" /> Real adapter</Badge>}
                </div>
                <p className="mt-3 text-sm text-slate-600">{meta.description}</p>
                <div className="mt-4 space-y-2 rounded-lg bg-paper p-3 text-xs">
                  <div className="flex items-center justify-between gap-2"><span className="text-slate-500">Status</span><Badge tone={item.status === 'connected' ? 'green' : item.status === 'error' ? 'red' : 'slate'}>{item.status === 'not_configured' ? 'Not configured' : item.status === 'connected' ? 'Connected' : item.status}</Badge></div>
                  <div className="flex items-center justify-between gap-2"><span className="text-slate-500">Configured</span><span className="font-medium text-ink">{item.configured ? 'Yes' : 'No'}</span></div>
                  <div className="flex items-center justify-between gap-2"><span className="text-slate-500">Last checked</span><span className="text-ink">{formatDate(item.last_checked_at)}</span></div>
                </div>
                <p className="mt-3 flex-1 text-xs leading-relaxed text-slate-500">{item.note}</p>
                <div className="mt-4">
                  <Button variant="secondary" className="w-full" loading={test.isPending && test.variables === item.category} onClick={() => test.mutate(item.category)}>
                    <CheckCircle2 className="h-4 w-4" /> Test connection
                  </Button>
                </div>
              </Card>
            )
          })}
        </div>
      )}

      <Card className="mt-6 flex items-start gap-3 border-amber-200 bg-amber-50/60 p-4">
        <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" />
        <div className="text-sm text-amber-950">
          <p className="font-semibold">Real sending is locked by default</p>
          <p className="mt-0.5 text-xs leading-relaxed text-amber-900/80">
            The mock email provider is active, so approved emails only create delivery records with message IDs like <span className="font-mono">mock-…</span>. To send real email with Resend, set <span className="font-mono">EMAIL_PROVIDER=resend</span>, <span className="font-mono">RESEND_API_KEY</span>, <span className="font-mono">EMAIL_FROM_ADDRESS</span> (on a verified domain) and <span className="font-mono">EMAIL_ALLOW_REAL_SEND=true</span>. Any SMTP server also works (<span className="font-mono">EMAIL_PROVIDER=smtp</span> with <span className="font-mono">SMTP_HOST</span>, <span className="font-mono">SMTP_PORT</span>, <span className="font-mono">SMTP_USERNAME</span>, <span className="font-mono">SMTP_PASSWORD</span>), and so does the Gmail API (<span className="font-mono">EMAIL_PROVIDER=gmail</span>, <span className="font-mono">GMAIL_ACCESS_TOKEN</span>). A timeout or dropped connection marks the delivery <span className="font-medium">unknown</span> and does not auto-retry, so a lead never gets the same email twice.
          </p>
        </div>
      </Card>
    </div>
  )
}
