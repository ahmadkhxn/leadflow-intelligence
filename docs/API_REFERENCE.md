# API Reference

Base URL: `/api/v1`. Health endpoints live at `/health/live` and `/health/ready` (no prefix). Interactive docs: `/docs` (Swagger) and `/openapi.json`.

All endpoints except `auth/register`, `auth/login`, `auth/refresh` and `auth/logout` require `Authorization: Bearer <access_token>`. Data is always scoped to the token owner.

## Error format

```json
{
  "error": { "code": "validation_error", "message": "The request body or parameters are invalid", "details": [{ "field": "email", "message": "value is not a valid email address" }] },
  "request_id": "1b3256ef9afb4f3c"
}
```

Common codes: `validation_error` (422), `unauthorized` (401), `invalid_credentials` (401), `invalid_refresh_token` (401), `forbidden` (403), `not_found` (404), `email_taken` (409), `conflict` (409), `rate_limited` (429), `internal_error` (500).

## Pagination

List endpoints return `{ "items": [...], "total": n, "page": 1, "page_size": 20 }`, with query parameters `page` (≥1) and `page_size` (1–100). Deliveries also accept `status`; drafts accept `status` and `campaign_id`.

## Health

| Method | Path | Description |
|---|---|---|
| GET | `/health/live` | `{"status":"alive","service","environment"}` |
| GET | `/health/ready` | `{"status":"ready","checks":{"database":"up","redis":"up"}}`, 503 if the database is down |

## Auth (`/auth`)

| Method | Path | Body / notes |
|---|---|---|
| POST | `/auth/register` | `{email, password (8+), full_name?, sender_name?, sender_title?, sender_company?}` → 201 `{user, tokens}`. 409 `email_taken`. |
| POST | `/auth/login` | `{email, password}` → 200 `{user, tokens}`. 401 `invalid_credentials`. Rate limited per IP + email. |
| POST | `/auth/refresh` | `{refresh_token}` → 200 `{user, tokens}` with a new refresh token; the old one is revoked. 401 `invalid_refresh_token` on reuse. |
| POST | `/auth/logout` | `{refresh_token}` → 204. Revokes the token. |
| GET | `/auth/me` | Current user profile. |
| PATCH | `/auth/me` | Any of `full_name, sender_name, sender_title, sender_company`. |

`tokens = {access_token, refresh_token, token_type: "bearer", expires_in}`.

## Imports (`/imports`)

| Method | Path | Body / notes |
|---|---|---|
| POST | `/imports` | `multipart/form-data` with `file` (CSV) and optional `campaign_id`. → 202 `{import_job, workflow_execution_id}`. Validates extension, size (`MAX_UPLOAD_BYTES`), row count (`MAX_CSV_ROWS`) and required `company_name` column. |
| GET | `/imports` | Paginated import jobs. |
| GET | `/imports/{import_id}` | Import job with row counters and `report` (invalid rows, duplicates, mapping). |

Accepted header aliases (case/punctuation-insensitive) include: `company_name`/`company`/`organisation`/`organization`, `company_website`/`website`/`url`/`domain`, `industry`/`sector`, `company_size`/`size`/`employees`, `country`/`location`, `contact_name`/`name`/`full_name`, `contact_email`/`email`, `job_title`/`title`/`role`/`position`, `linkedin_url`/`linkedin`, `source`.

## Leads and companies (`/leads`, `/companies`)

| Method | Path | Notes |
|---|---|---|
| GET | `/leads` | Query: `search`, `priority` (high/medium/low), `needs_review`, `sort` (score/newest/company/contact), `order` (asc/desc), `page`, `page_size`. |
| GET | `/leads/{lead_id}` | Lead detail with company, `original_data`, `score_history`, `drafts`, `enrichment` records. |
| PATCH | `/leads/{lead_id}` | Editable: `contact_name, contact_email, job_title, linkedin_url, source`. Invalid email → 422. |
| DELETE | `/leads/{lead_id}` | 204. Cascades to scores, drafts, deliveries. |
| GET | `/companies` | Query: `search`, pagination. |
| GET | `/companies/{company_id}` | Company with enrichment history and lead count. |
| PATCH | `/companies/{company_id}` | Editable: `name, website, industry, company_size, country, description, needs_review`. |

## Scoring (`/scoring-profiles`, `/scoring`)

| Method | Path | Notes |
|---|---|---|
| GET | `/scoring-profiles` | All profiles for the user. |
| POST | `/scoring-profiles` | `{name, description?, weights, criteria}` → 201. Weights must be positive; total ≤ 100. Name unique per user. |
| PATCH | `/scoring-profiles/{profile_id}` | Same fields; bumps `version`. |
| DELETE | `/scoring-profiles/{profile_id}` | 204. Default profile → 409. |
| POST | `/scoring-profiles/{profile_id}/set-default` | Makes it the default for new imports and re-scores. |
| POST | `/scoring/rescore` | `{profile_id?}` (default profile if omitted) → `{scored, profile_version, profile_name}`. |

Default weights: `job_title 30, company_fit 20, industry_fit 20, data_completeness 15, contactability 15`. Default criteria: target industries SaaS, Fintech, E-commerce, Healthcare, Cybersecurity, Artificial Intelligence, Software; employees 51–500; high ≥ 75, medium ≥ 55.

Each score has `breakdown = {job_title, company_fit, industry_fit, data_completeness, contactability, total}`, and each criterion has `{points, max_points, reason}`.

## Campaigns (`/campaigns`)

| Method | Path | Notes |
|---|---|---|
| GET | `/campaigns` | Paginated. |
| POST | `/campaigns` | `{name, objective?, tone? (professional/friendly/direct/casual), email_length? (short/medium/detailed), scoring_profile_id?, sender_name?, sender_title?}` → 201. |
| GET | `/campaigns/{campaign_id}` | One campaign. |
| PATCH | `/campaigns/{campaign_id}` | Same fields. |
| DELETE | `/campaigns/{campaign_id}` | 204; 409 if drafts exist. |

## Drafts (`/drafts`)

| Method | Path | Notes |
|---|---|---|
| GET | `/drafts` | Query: `status`, `campaign_id`, pagination. Includes lead, company, campaign and approved snapshot fields. |
| GET | `/drafts/{draft_id}` | Draft with `versions` (newest first) and `deliveries`. |
| PATCH | `/drafts/{draft_id}` | `{subject?, body?, cta?}`. Creates a new version, sets status `pending_approval`, clears the approved snapshot. 409 if sent or rejected. |
| POST | `/drafts/{draft_id}/approve` | Sets `approved` with snapshot of current version. Resumes the waiting workflow when no pending drafts remain. |
| POST | `/drafts/{draft_id}/reject` | `{reason?}`. Only `pending_approval` → `rejected`. Resumes waiting workflow if nothing remains pending. |
| POST | `/drafts/bulk-approve` | `{all_pending: true}` or `{draft_ids: [...]}` → `{approved, skipped, pending_remaining}`. Resumes waiting workflows. |
| POST | `/drafts/{draft_id}/send` | Queues and processes delivery for an approved draft. 409 if not approved. Idempotent for already sent drafts. |

Draft status: `pending_approval, approved, rejected, queued, sending, sent, failed, unknown`.

## Deliveries (`/deliveries`)

| Method | Path | Notes |
|---|---|---|
| GET | `/deliveries` | Query: `status`, pagination. Fields: `provider, provider_message_id, recipient, approved_version, attempt, status, error, idempotency_key, created_at, completed_at`. |
| GET | `/deliveries/{delivery_id}` | One delivery record. |

## Workflows (`/workflows`)

| Method | Path | Notes |
|---|---|---|
| GET | `/workflows` | Query: `status`, pagination. |
| GET | `/workflows/{execution_id}` | Run with `steps` in order: `name, status, attempt, max_attempts, output_metadata, retry_history, error, duration_ms`. |
| POST | `/workflows/{execution_id}/retry` | Failed run → resets failed step, keeps history, re-enqueues. 409 otherwise. |
| POST | `/workflows/{execution_id}/resume` | `waiting_approval` → allowed only when no drafts are pending. 409 otherwise. |
| POST | `/workflows/{execution_id}/cancel` | Cancels a pending/running/waiting run. 409 if finished. |

Run status: `pending, running, waiting_approval, completed, failed, cancelled`.

## Analytics (`/analytics`)

| Method | Path | Notes |
|---|---|---|
| GET | `/analytics/summary` | `total_leads, total_companies, enriched_companies, unscored_leads, average_score, pending_drafts, sent_deliveries, failed_deliveries, funnel {leads, enriched, scored, drafted, approved, sent}, priority_distribution, score_histogram, industry_distribution`. All values are counts over the user's rows. |

## Integrations (`/integrations`)

| Method | Path | Notes |
|---|---|---|
| GET | `/integrations` | One status object per category (`enrichment, llm, email`): `provider, mode (mock/real), configured, status, last_checked_at, note`. |
| POST | `/integrations/{category}/test` | Runs a safe provider check (no external sends) and stores the result in `integration_accounts`. |

## Audit (`/audit-logs`)

| Method | Path | Notes |
|---|---|---|
| GET | `/audit-logs` | Query: `action` (exact match), pagination. Fields: `action, entity_type, entity_id, details, created_at`. |

Example actions: `auth.registered`, `auth.login`, `import.created`, `workflow.completed`, `workflow.failed`, `draft.approved`, `draft.rejected`, `draft.sent`, `email.sent`, `lead.updated`, `lead.deleted`.
