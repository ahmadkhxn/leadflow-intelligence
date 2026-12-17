import { useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ArrowRight, CheckCircle2, Copy, Database, FileCheck2, FileUp, Filter, Gauge, Lock,
  MailCheck, PenLine, RefreshCw, Save, Send, ShieldCheck, UserCheck, Workflow,
} from 'lucide-react'
import { Badge, Card, PageHeader, cx } from '../components/ui'

type Phase = 'auto' | 'human'

interface Step {
  name: string
  title: string
  icon: any
  phase: Phase
  what: string
  points: string[]
  output: string
  failure: string
  link: { to: string; label: string }
}

const STEPS: Step[] = [
  {
    name: 'validate_file',
    title: 'Check the CSV',
    icon: FileCheck2,
    phase: 'auto',
    what: 'A workflow run starts when you upload a CSV. This step checks the file is readable and reads the header row.',
    points: [
      'Finds the columns and maps common header names to LeadFlow fields',
      'Counts the rows and rejects files above the row limit',
      'Stops the run at once when the file is empty or unreadable',
    ],
    output: 'Columns detected, file size and row count',
    failure: 'An empty or unreadable file stops the run. A clear error is shown on the workflow page.',
    link: { to: '/imports', label: 'Imports' },
  },
  {
    name: 'clean_records',
    title: 'Clean the rows',
    icon: Filter,
    phase: 'auto',
    what: 'Each row is trimmed and normalized before it can become a lead.',
    points: [
      'Trims spaces, lowercases emails and fixes website addresses',
      'Validates each row and rejects rows with no usable contact email',
      'Keeps examples of invalid rows in the import report',
    ],
    output: 'Clean rows, invalid row count and examples',
    failure: 'Invalid rows are skipped and reported. They do not stop the other rows.',
    link: { to: '/imports', label: 'Imports' },
  },
  {
    name: 'detect_duplicates',
    title: 'Remove duplicates',
    icon: Copy,
    phase: 'auto',
    what: 'The run finds rows that repeat a contact or a company already in your workspace.',
    points: [
      'Removes duplicates inside the same file',
      'Matches existing leads and companies in your workspace',
      'Marks unclear matches for review instead of merging them silently',
    ],
    output: 'Duplicate count, examples and review flags',
    failure: 'If this step fails, the run retries. No leads are saved until the next step succeeds.',
    link: { to: '/leads', label: 'Leads' },
  },
  {
    name: 'save_leads',
    title: 'Save leads and companies',
    icon: Save,
    phase: 'auto',
    what: 'New leads and companies are saved in PostgreSQL. Existing records are updated, not copied.',
    points: [
      'Creates or updates one company per domain',
      'Keeps the original imported values for audit',
      'Flags records that need a human review',
    ],
    output: 'Created, updated and review counts, plus the saved import report',
    failure: 'Saving runs as one step. If it fails, the database keeps the earlier state and you can retry the step.',
    link: { to: '/leads', label: 'Leads' },
  },
  {
    name: 'enrich_companies',
    title: 'Enrich companies',
    icon: Database,
    phase: 'auto',
    what: 'Company details are filled from the enrichment provider. The default provider is a safe local mock with no external calls.',
    points: [
      'Adds industry, size, location and description when they are missing',
      'Never overwrites values that came from your CSV',
      'Skips companies that are already enriched successfully',
    ],
    output: 'Companies enriched, skipped and failed',
    failure: 'Temporary errors retry with growing wait (3 attempts by default). Permanent errors stop after one try. Every attempt is saved in the retry history.',
    link: { to: '/integrations', label: 'Integrations' },
  },
  {
    name: 'calculate_scores',
    title: 'Score each lead',
    icon: Gauge,
    phase: 'auto',
    what: 'Each lead gets a 0–100 score with a breakdown, using the active scoring profile.',
    points: [
      'Default weights: job title 30, company fit 20, industry fit 20, data completeness 15, contactability 15',
      'Priority bands: high 75+, medium 55–74, low under 55',
      'The score breakdown is saved with the lead',
    ],
    output: 'Leads scored and the scoring profile version used',
    failure: 'Scoring is deterministic. If the step fails, a retry gives the same result.',
    link: { to: '/scoring', label: 'Scoring' },
  },
  {
    name: 'generate_email_drafts',
    title: 'Write email drafts',
    icon: PenLine,
    phase: 'auto',
    what: 'A personal first-touch draft is written for each lead, using the campaign brief and your sender profile.',
    points: [
      'Uses templates by default; an OpenAI-compatible model can be enabled in Integrations',
      'Uses the lead name, role, company and industry',
      'Each draft starts as Pending approval and can be edited',
    ],
    output: 'Drafts created and their IDs',
    failure: 'If the optional LLM fails, the draft falls back to the template. A draft is never lost.',
    link: { to: '/drafts', label: 'Drafts' },
  },
  {
    name: 'wait_for_approval',
    title: 'Wait for your approval',
    icon: UserCheck,
    phase: 'human',
    what: 'The automation stops here. Nothing is sent until a person approves or rejects each draft.',
    points: [
      'Approve or reject each draft, or approve all pending drafts at once',
      'Edit before approving: a new version is saved and the approval resets',
      'When every draft is decided, the run resumes by itself — no extra button needed',
    ],
    output: 'Pending, approved and rejected counts',
    failure: 'The run can wait as long as needed. You can also press Run now or cancel the run from the workflow page.',
    link: { to: '/drafts', label: 'Open draft queue' },
  },
  {
    name: 'send_approved_emails',
    title: 'Send approved emails',
    icon: Send,
    phase: 'auto',
    what: 'Approved drafts are queued in the outbox and sent by the background worker. The default email provider is a mock, so no real email leaves the system.',
    points: [
      'Sends the saved approved copy, not later edits',
      'One delivery per approved draft version, so nobody gets the same email twice',
      'A failed send can be re-sent from the draft',
    ],
    output: 'Queued and skipped counts',
    failure: 'Temporary mail errors retry. If the connection drops during send, the delivery is marked Unknown and is not retried automatically.',
    link: { to: '/deliveries', label: 'Deliveries' },
  },
]

const RULES = [
  {
    icon: RefreshCw,
    title: 'Retry temporary failures',
    text: 'Timeouts, network errors and 5xx replies retry with growing wait, up to 3 attempts by default. Bad input and auth errors stop at once. Every attempt is kept in the retry history.',
  },
  {
    icon: Lock,
    title: 'Pause for a person',
    text: 'The run stops at wait_for_approval. No email is sent until every draft in that run is approved or rejected.',
  },
  {
    icon: ShieldCheck,
    title: 'The approved copy is what sends',
    text: 'Editing a draft after approval creates a new version and resets approval. The sender always uses the saved approved subject, body and call to action.',
  },
  {
    icon: MailCheck,
    title: 'Never send twice',
    text: 'Each approved draft version has a unique delivery key. Retries reuse the same delivery record. An unclear outcome is marked Unknown and is never retried automatically.',
  },
]

const PHASES: { label: string; note: string; steps: number[]; human?: boolean }[] = [
  { label: 'Automatic · steps 1–7', note: 'Starts as soon as you import a CSV. Each step saves its status, attempts, duration and output in PostgreSQL.', steps: [0, 1, 2, 3, 4, 5, 6] },
  { label: 'You decide · step 8', note: 'The run waits for a human decision. When every draft is decided, it resumes by itself.', steps: [7], human: true },
  { label: 'Automatic · step 9', note: 'Queues approved email in the outbox and sends it. Rejected drafts are never sent.', steps: [8] },
]

export default function HowItWorksPage() {
  const [selected, setSelected] = useState(0)
  const step = STEPS[selected]
  const Icon = step.icon

  return (
    <div>
      <PageHeader
        eyebrow="Overview"
        title="How the automation works"
        description="One CSV import starts a durable workflow. It runs seven steps by itself, pauses for your approval, then sends the approved email through the outbox."
        actions={
          <>
            <Link to="/workflows" className="btn-secondary"><Workflow className="h-4 w-4" /> View workflow runs</Link>
            <Link to="/imports" className="btn-primary"><FileUp className="h-4 w-4" /> Import leads</Link>
          </>
        }
      />

      <Card className="overflow-hidden">
        <div className="border-b border-line px-5 py-4">
          <h2 className="font-display text-lg text-ink">Pipeline map</h2>
          <p className="mt-0.5 text-sm text-slate-500">Nine saved steps. Seven run automatically, one waits for you, and one sends after your approval.</p>
        </div>
        <div className="grid gap-3 p-4 lg:grid-cols-[1.7fr_1fr_1fr] lg:p-5">
          {PHASES.map((phase, idx) => (
            <div
              key={phase.label}
              className={cx(
                'rounded-xl border p-4',
                phase.human ? 'border-amber-300/80 bg-amber-50/70' : 'border-line bg-paper/70',
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <p className={cx('text-[11px] font-semibold uppercase tracking-[0.12em]', phase.human ? 'text-amber-800' : 'text-navy-700')}>{phase.label}</p>
                {idx < PHASES.length - 1 && <ArrowRight className="hidden h-4 w-4 text-slate-300 lg:block" />}
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {phase.steps.map((i) => {
                  const s = STEPS[i]
                  const StepIcon = s.icon
                  return (
                    <button
                      key={s.name}
                      type="button"
                      onClick={() => setSelected(i)}
                      className={cx(
                        'inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors',
                        selected === i
                          ? 'border-navy-900 bg-navy-900 text-white'
                          : phase.human
                            ? 'border-amber-200 bg-white text-amber-900 hover:border-amber-300'
                            : 'border-line bg-white text-slate-700 hover:border-navy-200 hover:text-navy-800',
                      )}
                    >
                      <span className={cx('grid h-4 w-4 place-items-center rounded-full text-[10px] font-semibold', selected === i ? 'bg-white/15 text-white' : 'bg-slate-100 text-slate-600')}>{i + 1}</span>
                      <StepIcon className="h-3.5 w-3.5" />
                      {s.title}
                    </button>
                  )
                })}
              </div>
              <p className={cx('mt-3 text-xs leading-relaxed', phase.human ? 'text-amber-900/80' : 'text-slate-500')}>{phase.note}</p>
            </div>
          ))}
        </div>
      </Card>

      <div className="mt-6">
        <div className="mb-3">
          <h2 className="font-display text-xl text-ink">Step by step</h2>
          <p className="text-sm text-slate-500">Pick a step to see what it does, what it saves, and what happens if it fails.</p>
        </div>
        <div className="grid gap-5 lg:grid-cols-[320px_1fr]">
          <Card className="p-2">
            <ol className="space-y-0.5">
              {STEPS.map((s, i) => {
                const StepIcon = s.icon
                const active = selected === i
                return (
                  <li key={s.name}>
                    <button
                      type="button"
                      onClick={() => setSelected(i)}
                      className={cx(
                        'flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left transition-colors',
                        active ? 'bg-navy-50 text-navy-900' : 'text-slate-600 hover:bg-paper hover:text-ink',
                      )}
                    >
                      <span className={cx('grid h-7 w-7 shrink-0 place-items-center rounded-lg text-xs font-semibold', active ? 'bg-navy-900 text-white' : 'bg-slate-100 text-slate-600')}>{i + 1}</span>
                      <StepIcon className={cx('h-4 w-4 shrink-0', active ? 'text-navy-800' : 'text-slate-400')} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-medium">{s.title}</span>
                        <span className={cx('block text-[11px]', s.phase === 'human' ? 'text-amber-700' : 'text-slate-400')}>{s.phase === 'human' ? 'Human decision' : 'Automatic'}</span>
                      </span>
                    </button>
                  </li>
                )
              })}
            </ol>
          </Card>

          <Card className="p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex items-start gap-3">
                <div className={cx('rounded-xl p-2.5', step.phase === 'human' ? 'bg-amber-50 text-amber-800' : 'bg-navy-50 text-navy-700')}>
                  <Icon className="h-5 w-5" />
                </div>
                <div>
                  <p className="label">Step {selected + 1} of {STEPS.length}</p>
                  <h3 className="font-display text-xl leading-tight text-ink">{step.title}</h3>
                  <p className="mt-0.5 font-mono text-[11px] text-slate-500">{step.name}</p>
                </div>
              </div>
              {step.phase === 'human' ? <Badge tone="amber">Waits for you</Badge> : <Badge tone="navy">Runs automatically</Badge>}
            </div>

            <p className="mt-4 text-sm leading-relaxed text-slate-700">{step.what}</p>

            <ul className="mt-4 space-y-2">
              {step.points.map((point) => (
                <li key={point} className="flex items-start gap-2 text-sm text-slate-700">
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                  <span>{point}</span>
                </li>
              ))}
            </ul>

            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              <div className="rounded-lg border border-line bg-paper p-3">
                <p className="label">What it saves</p>
                <p className="mt-1 text-sm text-ink">{step.output}</p>
              </div>
              <div className="rounded-lg border border-line bg-paper p-3">
                <p className="label">If something goes wrong</p>
                <p className="mt-1 text-sm text-ink">{step.failure}</p>
              </div>
            </div>

            <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
              <p className="text-xs text-slate-500">Every step stores its status, attempts, duration and output on the workflow run.</p>
              <Link to={step.link.to} className="btn-secondary text-xs">
                {step.link.label} <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          </Card>
        </div>
      </div>

      <div className="mt-8">
        <div className="mb-3">
          <h2 className="font-display text-xl text-ink">Built to be safe</h2>
          <p className="text-sm text-slate-500">Four rules that protect your data and your leads.</p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {RULES.map((rule) => {
            const RuleIcon = rule.icon
            return (
              <Card key={rule.title} className="p-5">
                <div className="inline-flex rounded-lg bg-navy-50 p-2 text-navy-700"><RuleIcon className="h-5 w-5" /></div>
                <h3 className="mt-3 font-display text-base text-ink">{rule.title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-slate-600">{rule.text}</p>
              </Card>
            )
          })}
        </div>
      </div>

      <Card className="mt-6 overflow-hidden border-navy-900 bg-navy-950 text-white">
        <div className="grid gap-6 p-6 lg:grid-cols-[1fr_auto] lg:items-center">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-white/45">Try it live</p>
            <h2 className="mt-1 font-display text-2xl tracking-tight">See the automation run on your own leads</h2>
            <ol className="mt-3 space-y-1.5 text-sm text-white/75">
              <li><span className="font-semibold text-white">1.</span> Import a CSV of leads. The workflow starts by itself.</li>
              <li><span className="font-semibold text-white">2.</span> Review the drafts and approve or reject each one.</li>
              <li><span className="font-semibold text-white">3.</span> Watch the run resume and the approved emails go to Deliveries.</li>
            </ol>
          </div>
          <div className="flex flex-wrap gap-2">
            <Link to="/imports" className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-white px-3.5 py-2 text-sm font-medium text-navy-950 hover:bg-white/90">
              <FileUp className="h-4 w-4" /> Import leads
            </Link>
            <Link to="/workflows" className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-white/20 px-3.5 py-2 text-sm font-medium text-white hover:bg-white/10">
              Workflow runs <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
        </div>
      </Card>
    </div>
  )
}
