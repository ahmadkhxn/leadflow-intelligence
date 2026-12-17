# Database Design

PostgreSQL 16, SQLAlchemy 2.0 (sync), Alembic migration `c9d0cb61d4f3_initial_schema` (17 tables). All primary keys are UUIDs. All timestamps are timezone-aware UTC.

## ER diagram

```mermaid
erDiagram
    users ||--o{ refresh_tokens : has
    users ||--o{ import_jobs : owns
    users ||--o{ companies : owns
    users ||--o{ leads : owns
    users ||--o{ enrichment_records : owns
    users ||--o{ scoring_profiles : owns
    users ||--o{ lead_scores : owns
    users ||--o{ campaigns : owns
    users ||--o{ email_drafts : owns
    users ||--o{ email_delivery_records : owns
    users ||--o{ workflow_executions : owns
    users ||--o{ integration_accounts : owns
    users ||--o{ audit_logs : writes

    import_jobs ||--o{ leads : "imported from"
    companies ||--o{ leads : "has contacts"
    companies ||--o{ enrichment_records : "enriched by"
    leads ||--o{ lead_scores : "scored by"
    scoring_profiles ||--o{ lead_scores : "produces"
    scoring_profiles |o--o{ campaigns : "default for"
    leads ||--o{ email_drafts : "receives"
    campaigns ||--o{ email_drafts : "groups"
    email_drafts ||--o{ email_draft_versions : "has versions"
    email_drafts ||--o{ email_delivery_records : "delivered by"
    workflow_executions ||--o{ workflow_steps : "has steps"
```

## Tables

### Identity and access
| Table | Key columns | Notes |
|---|---|---|
| `users` | `email` (unique), `password_hash`, sender fields | Argon2id password hash. Sender fields feed email signatures. |
| `refresh_tokens` | `user_id`, `token_hash` (unique), `expires_at`, `revoked_at` | Only a SHA-256 hash is stored. Rotation revokes the old token. |

### Ingestion and data
| Table | Key columns | Constraints / indexes |
|---|---|---|
| `import_jobs` | `user_id`, `filename`, `status`, `raw_content`, row counters, `report` JSONB, `workflow_execution_id` | Stores the CSV and the final per-row report. |
| `companies` | `user_id`, `name`, `normalized_name`, `domain`, `industry`, `company_size`, `country`, `description`, `employee_count`, `dedupe_key`, `needs_review` | `UNIQUE (user_id, dedupe_key)`; index `(user_id, normalized_name)`. |
| `leads` | `user_id`, `company_id`, `import_job_id`, `contact_name`, `contact_email`, `original_contact_email`, `job_title`, `linkedin_url`, `source`, `original_data` JSONB, `dedupe_key` | `UNIQUE (user_id, dedupe_key)`; indexes on email, created_at. |

**Deduplication keys**
- Lead: lowercase email if valid; else LinkedIn URL; else `name@domain` or `name@normalized-company`.
- Company: registrable domain (e.g. `brightloop.io`); else normalized company name (legal suffixes like "Inc", "Ltd" removed).
- Fuzzy company name matches (same name, different case/punctuation) are flagged `needs_review` instead of merged.

### Enrichment and scoring
| Table | Key columns | Notes |
|---|---|---|
| `enrichment_records` | `company_id`, `provider`, `provider_type`, `status`, `data` JSONB, `fields_updated`, `error`, `duration_ms` | One row per provider call attempt (success or failure). |
| `scoring_profiles` | `user_id`, `name`, `weights` JSONB, `criteria` JSONB, `version`, `is_default` | `UNIQUE (user_id, name)`. Editing bumps `version`. One default per user (enforced in service). |
| `lead_scores` | `lead_id`, `scoring_profile_id`, `profile_name`, `profile_version`, `score`, `priority`, `breakdown` JSONB | Score history kept per lead. Latest = most recent `created_at`. |

### Outreach
| Table | Key columns | Notes |
|---|---|---|
| `campaigns` | `user_id`, `name`, `objective`, `tone`, `email_length`, `scoring_profile_id`, sender fields | Tone: professional / friendly / direct / casual. Length: short / medium / detailed. |
| `email_drafts` | `lead_id`, `campaign_id`, `subject`, `body`, `cta`, `status`, `version`, `approved_version`, `approved_subject`, `approved_body`, `approved_cta`, `approved_at`, `sent_at` | Status: `pending_approval → approved / rejected`, then `queued → sending → sent / failed / unknown`. Approved snapshot columns freeze what the human approved. |
| `email_draft_versions` | `draft_id`, `version`, `subject`, `body`, `cta`, `generation_method`, `created_by_id` | `UNIQUE (draft_id, version)`. Full history of generated and edited versions. |
| `email_delivery_records` | `draft_id`, `provider`, `provider_message_id`, `recipient`, `approved_version`, `attempt`, `idempotency_key`, `status`, `error` | `UNIQUE (idempotency_key)`. Key = `draft:{draft_id}:v{approved_version}`, so one approved version is sent at most once. |

### Workflow, integration, audit
| Table | Key columns | Notes |
|---|---|---|
| `workflow_executions` | `user_id`, `workflow_type`, `status`, `current_step`, `idempotency_key`, `context` JSONB, `error`, `duration_ms` | `UNIQUE (user_id, workflow_type, idempotency_key)` prevents duplicate runs per import. Status: `pending, running, waiting_approval, completed, failed, cancelled`. |
| `workflow_steps` | `workflow_execution_id`, `name`, `status`, `attempt`, `max_attempts`, `input_metadata`, `output_metadata`, `retry_history` JSONB, `error`, duration | `UNIQUE (workflow_execution_id, name)`. One row per step with its retry history. |
| `integration_accounts` | `user_id`, `category`, `provider`, `status`, `config`, `encrypted_secret` | `UNIQUE (user_id, category, provider)`. Secrets encrypted with Fernet when stored. |
| `audit_logs` | `user_id`, `action`, `entity_type`, `entity_id`, `details` JSONB | Index `(user_id, created_at)`. No secrets or email bodies. |
| `outbox_events` | `event_type`, `payload` JSONB, `status`, `available_at`, `attempts`, `error`, `published_at` | Index `(status, available_at)` for the sweep. Status: `pending, processing, published, failed`. |

## Deletion behavior

- Deleting a lead cascades to its scores, drafts, draft versions and delivery records.
- Deleting a company cascades to its leads and enrichment records.
- Deleting a scoring profile sets `lead_scores.scoring_profile_id` to NULL but keeps `profile_name` and `profile_version`.
- Deleting a user cascades to all user-owned rows; `audit_logs.user_id` is set to NULL.

## Migration

```bash
cd backend && ../.venv/bin/alembic upgrade head
```

Autogenerate needs the target database reachable and `migrations/versions/` to exist.
