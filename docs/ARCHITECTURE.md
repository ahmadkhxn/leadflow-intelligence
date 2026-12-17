# Architecture

## Components

```mermaid
flowchart TB
    subgraph Client
        UI[React 18 + TypeScript + Vite<br/>Tailwind, React Query, Recharts]
    end

    subgraph Backend["FastAPI process"]
        API[REST API /api/v1<br/>JWT auth, rate limit, error envelope]
        SVC[Domain services<br/>ingestion, enrichment, scoring, email, outbox, workflow]
        API --> SVC
    end

    subgraph Async["Celery process"]
        W[Celery worker<br/>run_workflow, dispatch_outbox]
        BEAT[Celery beat<br/>outbox sweep every 10s]
    end

    PG[(PostgreSQL 16<br/>17 tables)]
    RD[(Redis 7<br/>broker, results, cache, rate limit)]
    ENR[Enrichment provider<br/>mock / generic HTTP]
    LLM[LLM provider<br/>template / OpenAI-compatible]
    MAIL[Email provider<br/>mock / Gmail]

    UI -->|JSON over /api/v1| API
    UI -->|Vite proxy in dev, nginx in Docker| API
    SVC --> PG
    SVC --> RD
    SVC -->|enqueue task| RD
    RD --> W
    RD --> BEAT
    W --> PG
    W --> RD
    W --> ENR
    W --> LLM
    W --> MAIL
```

## Request flow

1. The browser sends requests to `/api/v1` with a bearer access token (15 minutes). On 401 the client calls `/auth/refresh` once and retries the request. Refresh tokens rotate and are stored hashed.
2. Middleware assigns a 16-character request ID, logs one JSON line per request and wraps all errors as `{"error": {"code", "message", "details"}, "request_id"}`.
3. `POST /api/v1/imports` validates the file (type, size, row count, required `company_name` column), stores the raw CSV and creates an `import_jobs` row and a `workflow_executions` row with idempotency key `import:{import_job_id}`. It enqueues `workflow.run` and returns HTTP 202.
4. The Celery worker runs the workflow steps in order and persists each step (`workflow_steps`). The run stops at `wait_for_approval`.
5. A user approves, rejects or edits drafts in the UI. When every draft of the run is decided (or all remaining ones are rejected), the workflow resumes automatically. Edits create a new draft version and reset approval.
6. `send_approved_emails` queues deliveries through the outbox. The worker sends with the approved snapshot, writes `email_delivery_records` and marks the draft `sent`.
7. The outbox sweep (`celery beat`) retries any pending outbox events as a safety net.

## Step pipeline

```mermaid
flowchart LR
    V[validate_file] --> C[clean_records] --> D[detect_duplicates] --> S[save_leads] --> E[enrich_companies] --> SC[calculate_scores] --> G[generate_email_drafts] --> WA[wait_for_approval] --> SA[send_approved_emails]
```

See [WORKFLOW_ENGINE.md](WORKFLOW_ENGINE.md) for states and failure behavior.

## Layering rules

- **Routers** (`app/api/*`) parse and validate input, enforce auth and tenant scope, and call services. They never contain business rules.
- **Services** (`app/services/*`) hold all business logic and work with plain SQLAlchemy sessions, so they can be called from both API and Celery tasks.
- **Models** (`app/models.py`) use SQLite/PostgreSQL-compatible types. PostgreSQL uses `JSONB` and `UUID`.
- **Core** (`app/core/*`) is shared infrastructure: settings, logging, errors, security, Redis, rate limit, dependencies.
- **Tenant isolation:** every user-owned table has `user_id`, and every query filters on the current user. Tests check that a second user gets 404 or an empty list.

## Frontend

- React 18 + TypeScript + Vite 6 + Tailwind 3.4, React Query for server state, Axios client with one-shot token refresh, React Router 6.
- 15 pages: Login, Register, Dashboard, Imports, Leads, Lead detail, Drafts, Campaigns, Deliveries, Workflows, Workflow detail, Scoring, Integrations, Audit log, Settings.
- The backend is the only authority for scores, statuses and approval rules. The UI renders what the API returns.

## Deployment shape

- Dev: Vite dev server proxies `/api` and `/health` to `127.0.0.1:8000`.
- Docker: nginx serves the built SPA and proxies `/api` and `/health` to the `api` service. Worker and beat run as separate containers on the same image.
