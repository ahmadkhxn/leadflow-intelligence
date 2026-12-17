# Workflow Engine

The engine runs the `lead_pipeline` workflow. Every run and every step is stored in PostgreSQL, so progress, retries and failures survive a worker restart.

## State machine

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> running: worker starts
    running --> running: step fails, retry with backoff
    running --> waiting_approval: all drafts pending
    waiting_approval --> running: every draft decided
    running --> completed: send_approved_emails done
    running --> failed: retries exhausted
    failed --> running: POST /retry (step counter reset)
    pending --> cancelled: POST /cancel
    running --> cancelled: POST /cancel
    waiting_approval --> cancelled: POST /cancel
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

## Steps

```mermaid
flowchart TD
    V[1. validate_file<br/>type, size, rows, required column] --> C[2. clean_records<br/>map headers, clean values, reject bad rows]
    C --> D[3. detect_duplicates<br/>in-file dedupe, fuzzy company flags]
    D --> S[4. save_leads<br/>upsert companies + leads, save report]
    S --> E[5. enrich_companies<br/>provider per company, fill empty fields]
    E --> SC[6. calculate_scores<br/>explainable score per lead]
    SC --> G[7. generate_email_drafts<br/>campaign, version 1 drafts]
    G --> WA{8. wait_for_approval<br/>pending drafts?}
    WA -->|yes| PAUSE[[paused]]
    WA -->|no| SA[9. send_approved_emails<br/>queue approved drafts in outbox]
    PAUSE -->|all decided| SA
```

| Step | Input | Output metadata (examples) |
|---|---|---|
| `validate_file` | CSV stored on the import job | `filename`, `total_rows`, `columns_found` |
| `clean_records` | Raw CSV text | `total_rows`, `invalid_rows`, `columns_mapped`, valid rows |
| `detect_duplicates` | Clean rows | `duplicate_rows`, `review_flags`, examples |
| `save_leads` | Rows + import job | `created_rows`, `updated_rows`, `companies_created` |
| `enrich_companies` | Company ids from this run | `companies_considered`, `companies_enriched`, `records_failed` |
| `calculate_scores` | Lead ids from this run | `profile_id`, `profile_version`, `leads_scored` |
| `generate_email_drafts` | Lead ids, campaign | `campaign_id`, `drafts_created`, `drafts_existing` |
| `wait_for_approval` | Drafts in campaign | `total`, `pending`, `approved`, `rejected` |
| `send_approved_emails` | Approved drafts | `total`, `queued`, `skipped` |

Steps after a failed step are not created. Steps before it stay `succeeded`, and the imported data is kept.

## Retries and backoff

```mermaid
sequenceDiagram
    participant W as Celery worker
    participant DB as PostgreSQL
    participant R as Redis
    participant P as Enrichment provider
    W->>DB: step enrich_companies attempt 1
    W->>R: INCR enrich:sim:workflow:{id} → 1
    W->>P: lookup company
    P-->>W: TransientProviderError (simulated timeout)
    W->>DB: step failed, retry_history += {attempt 1, retryable true}
    W->>W: sleep backoff (1s, 2s, 4s capped)
    W->>DB: step enrich_companies attempt 2
    W->>R: INCR → 2 (above limit)
    W->>P: lookup company
    P-->>W: success
    W->>DB: step succeeded (attempt 2, 1 retry in history)
```

- Each step has `max_attempts` (default 3) and an `attempt` counter that starts at 1 on the first try.
- **Transient errors** (`TransientProviderError`, network errors, timeouts, 5xx) are retried. Each failure is appended to `retry_history` as `{attempt, error, at, retryable}`.
- **Permanent errors** (`PermanentProviderError`, validation errors) stop immediately and are not retried.
- Backoff: `WORKFLOW_RETRY_BACKOFF_SECONDS` (default 2) doubled per attempt, capped. Tests and the demo set it to 0–1 seconds.
- When attempts are exhausted, the step and run become `failed` with the error message. `POST /workflows/{id}/retry` resets failed steps to pending, keeps earlier retry history, and enqueues the run again. Resume from `wait_for_approval` is not allowed until all drafts are decided.

## Enrichment timeout simulation

When `ENRICHMENT_SIMULATE_FAILURE=true`, the mock provider uses the Redis counter `enrich:sim:workflow:{workflow_id}` (1-hour TTL). The first `ENRICHMENT_FAIL_FIRST_ATTEMPTS` calls of a run raise a transient timeout. With the demo settings (1 failure, 3 max attempts) attempt 1 fails, attempt 2 succeeds, and the retry history shows the timeout.

## Human approval pause and resume

```mermaid
sequenceDiagram
    participant U as User
    participant API as FastAPI
    participant DB as PostgreSQL
    participant W as Worker
    W->>DB: wait_for_approval: N drafts pending → run status waiting_approval
    U->>API: POST /drafts/bulk-approve (or approve/reject each)
    API->>DB: drafts approved, approved snapshot saved
    API->>DB: count pending drafts in campaign
    alt pending = 0
        API->>W: enqueue workflow.run (resume)
        W->>DB: wait_for_approval succeeded, send_approved_emails runs
    else pending > 0
        API-->>U: run stays waiting_approval
    end
```

- Editing an approved draft creates a new version, sets status back to `pending_approval`, and clears the approved snapshot. The send step always uses `approved_subject` / `approved_body` / `approved_cta` and `approved_version`.
- A run that was cancelled does not resume when drafts are decided later.

## Outbox and idempotent delivery

```mermaid
flowchart LR
    S[send_approved_emails / POST drafts id send] --> OB[(outbox_events<br/>pending)]
    OB --> T[Celery: outbox.dispatch]
    T --> D{delivery exists for<br/>draft + approved version?}
    D -->|yes| SKIP[skip]
    D -->|no| SEND[create delivery record + call provider]
    SEND -->|success| SENT[delivery sent, draft sent]
    SEND -->|transient error, attempts left| RETRY[status pending, available_at = now + backoff]
    SEND -->|transient error, no attempts left| FAIL[delivery failed, draft failed]
    SEND -->|permanent error| PERM[delivery failed, draft failed, no retry]
    SEND -->|timeout / ambiguous| UNK[delivery unknown, draft unknown, no auto retry]
```

- One delivery record per `draft:{id}:v{approved_version}` (unique `idempotency_key`).
- A timeout on a real send is ambiguous: the email may have left. The engine marks it `unknown` and does not retry, so a lead never gets the same email twice. A human can inspect it.
- `send` on an already sent draft is idempotent and returns the existing record.
- `celery beat` runs `outbox.dispatch` every 10 seconds to process events left pending by a crash or a failed dispatch task.

## Idempotency summary

| Operation | Key | Effect of repeat |
|---|---|---|
| Import workflow | `import:{import_job_id}` | No second workflow run for the same import |
| Draft generation per run | existing draft for lead + campaign in this run | Existing draft reused (`drafts_existing`) |
| Send | `draft:{id}:v{version}` | Same delivery returned; no second provider call |
| Outbox event | unique per delivery record | Published events are not dispatched again |

## Logs

- API logs: one JSON line per request with `request_id`, `method`, `path`, `status`, `duration_ms`.
- Workflow logs: each step records `started_at`, `completed_at`, `duration_ms`, `attempt`, `output_metadata`, `error`, `retry_history` in `workflow_steps`. The Workflow detail page shows this timeline, including the failed attempt and its error message.
- Worker logs: standard Celery logs plus the same JSON logger for step start, failure and completion.
