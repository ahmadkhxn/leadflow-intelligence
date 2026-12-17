export interface User {
  id: string
  email: string
  full_name: string
  sender_name: string
  sender_title: string
  sender_company: string
  created_at: string
}

export interface Tokens {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface Company {
  id: string
  name: string
  website: string | null
  domain: string | null
  industry: string | null
  company_size: string | null
  country: string | null
  description: string | null
  employee_count: number | null
  needs_review: boolean
  created_at: string
  updated_at: string
}

export interface Score {
  id: string
  lead_id: string
  score: number
  priority: 'high' | 'medium' | 'low' | string
  profile_name: string
  profile_version: number
  breakdown: Record<string, any>
  created_at: string
}

export interface Lead {
  id: string
  company_id: string
  contact_name: string
  contact_email: string | null
  job_title: string | null
  linkedin_url: string | null
  source: string | null
  needs_review: boolean
  created_at: string
  updated_at: string
  company: Company
  latest_score: Score | null
  latest_draft_status: string | null
}

export interface LeadDetail extends Lead {
  original_data: Record<string, any> | null
  score_history: Score[]
  drafts: { id: string; subject: string; status: string; version: number; campaign_id: string; created_at: string }[]
  enrichment: EnrichmentRecord[]
}

export interface EnrichmentRecord {
  id: string
  company_id: string
  provider: string
  provider_type: string
  status: string
  data: Record<string, any> | null
  fields_updated: string[] | null
  error: string | null
  duration_ms: number | null
  created_at: string
  completed_at: string | null
}

export interface ImportJob {
  id: string
  filename: string
  status: string
  total_rows: number
  valid_rows: number
  invalid_rows: number
  duplicate_rows: number
  created_rows: number
  updated_rows: number
  skipped_rows: number
  report: Record<string, any> | null
  error: string | null
  workflow_execution_id: string | null
  created_at: string
  completed_at: string | null
}

export interface WorkflowStep {
  id: string
  name: string
  status: string
  attempt: number
  max_attempts: number
  input_metadata: Record<string, any> | null
  output_metadata: Record<string, any> | null
  retry_history: { attempt: number; error: string; at: string; retryable?: boolean }[] | null
  error: string | null
  started_at: string | null
  completed_at: string | null
  duration_ms: number | null
}

export interface Workflow {
  id: string
  workflow_type: string
  status: string
  current_step: string | null
  idempotency_key: string | null
  error: string | null
  started_at: string | null
  completed_at: string | null
  duration_ms: number | null
  created_at: string
  steps?: WorkflowStep[]
}

export interface ScoringProfile {
  id: string
  name: string
  description: string
  weights: Record<string, number>
  criteria: Record<string, any>
  version: number
  is_default: boolean
  created_at: string
  updated_at: string
}

export interface Campaign {
  id: string
  name: string
  objective: string
  tone: string
  email_length: string
  scoring_profile_id: string | null
  sender_name: string
  sender_title: string
  status: string
  created_at: string
  updated_at: string
}

export interface DraftVersion {
  id: string
  version: number
  subject: string
  body: string
  cta: string
  generation_method: string
  note: string | null
  created_at: string
}

export interface Delivery {
  id: string
  draft_id: string
  provider: string
  provider_message_id: string | null
  recipient: string
  approved_version: number
  attempt: number
  status: string
  error: string | null
  started_at: string | null
  completed_at: string | null
  created_at: string
}

export interface Draft {
  id: string
  lead_id: string
  campaign_id: string
  subject: string
  body: string
  cta: string
  status: string
  generation_method: string
  generation_metadata: Record<string, any> | null
  version: number
  approved_version: number | null
  approved_subject: string | null
  approved_body: string | null
  approved_cta: string | null
  approved_at: string | null
  rejected_at: string | null
  sent_at: string | null
  created_at: string
  updated_at: string
  lead_name: string
  lead_email: string | null
  lead_title: string | null
  company_name: string
  score: number | null
  priority: string | null
  versions: DraftVersion[]
  deliveries: Delivery[]
}

export interface LabelCount {
  label: string
  count: number
}

export interface AnalyticsSummary {
  total_leads: number
  total_companies: number
  enriched_companies: number
  unscored_leads: number
  average_score: number | null
  priority_distribution: LabelCount[]
  draft_status_counts: LabelCount[]
  delivery_status_counts: LabelCount[]
  workflow_status_counts: LabelCount[]
  industry_distribution: LabelCount[]
  country_distribution: LabelCount[]
  score_histogram: LabelCount[]
  funnel: Record<string, number>
}

export interface IntegrationStatus {
  category: string
  provider: string
  mode: string
  configured: boolean
  status: string
  last_checked_at: string | null
  note: string
}

export interface AuditLog {
  id: string
  user_id: string | null
  action: string
  entity_type: string
  entity_id: string | null
  details: Record<string, any> | null
  created_at: string
}
