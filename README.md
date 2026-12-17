# LeadFlow Intelligence

B2B lead intelligence and go-to-market automation platform. It turns a raw CSV of leads into clean, scored, enriched records, generates personalized email drafts, waits for a human to approve each one, and delivers them through a reliable outbox.

Built as a portfolio project for a startup founder: **FastAPI · PostgreSQL · Redis · Celery · Pandas · HTTPX · React · TypeScript · Vite · Tailwind**.

> **Live demo:** <https://leadflow-intelligence-web.vercel.app>  
> **API health:** <https://leadflow-intelligence-api.vercel.app/health/ready>

> Email delivery is **mock by default**. No real email is sent unless you configure a provider and set `EMAIL_ALLOW_REAL_SEND=true`.

## What it does

1. **CSV import** with header mapping, validation, cleaning, duplicate detection and a per-row report.
2. **Durable workflow engine** (9 persisted steps) with bounded retries, backoff, retry history, pause for approval, resume, cancel and manual retry.
3. **Company enrichment** through a provider interface: deterministic mock provider by default, generic HTTP adapter for a real API. Enrichment fills only empty fields.
4. **Explainable lead scoring**: weighted criteria (job title, company fit, industry fit, data completeness, contactability) with a per-criterion breakdown and versioned scoring profiles.
5. **Email draft generation**: deterministic templates by default, optional OpenAI-compatible LLM with a template fallback. Draft edits create versions and reset approval.
6. **Human approval gate**: drafts cannot be sent before approval; the send step uses the approved snapshot; the workflow resumes automatically when every draft in the run is decided.
7. **Reliable delivery**: transactional outbox, idempotency key per draft + approved version, retry with backoff for transient errors, permanent errors not retried, and `unknown` status for ambiguous timeouts so a lead never gets the same email twice.
8. **Operations**: audit log, analytics from real database rows, integration status and connection tests, structured JSON logs with request IDs, health endpoints.

## Architecture at a glance

```mermaid
flowchart LR
    U[Browser<br/>React + Vite] -->|/api/v1| A[FastAPI API]
    A --> P[(PostgreSQL)]
    A --> R[(Redis)]
    A -->|enqueue| C[Celery worker]
    C --> P
    C --> R
    B[Celery beat<br/>outbox sweep] --> R
    C -->|approved drafts| X[Mock / SMTP / Gmail provider]
    A -->|mock / HTTP| E[Enrichment provider]
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full design.

## Quick start (local)

Requirements: Python 3.12, Node 20+, PostgreSQL 16, Redis 7.

```bash
# 1. Environment
cp .env.example .env
# Set SECRET_KEY (32+ random chars) and ENCRYPTION_KEY (optional Fernet key).

# 2. Backend dependencies
python3.12 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt

# 3. Database (create user + databases once)
psql -U postgres -c "CREATE USER leadflow WITH PASSWORD 'leadflow';"
psql -U postgres -c "CREATE DATABASE leadflow OWNER leadflow;"
psql -U postgres -c "CREATE DATABASE leadflow_test OWNER leadflow;"

# 4. Migrations
cd backend && ../.venv/bin/alembic upgrade head && cd ..

# 5. API (terminal 1)
cd backend && ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000

# 6. Worker (terminal 2)
cd backend && ../.venv/bin/celery -A app.worker.celery_app worker --loglevel=INFO --pool=solo

# 7. Outbox sweep timer (terminal 3, optional safety net)
cd backend && ../.venv/bin/celery -A app.worker.celery_app beat --loglevel=INFO

# 8. Frontend (terminal 4)
cd frontend && npm install && npm run dev
```

Open <http://127.0.0.1:5173>. API docs: <http://127.0.0.1:8000/docs>.

To run without a worker, set `CELERY_TASK_ALWAYS_EAGER=true` in `.env`. Tasks then run inline in the API process.

## Tests

```bash
cd backend && ../.venv/bin/python -m pytest tests -q
```

- 57 tests, 6 files. They use a separate database (`leadflow_test`), Redis DB 15, eager Celery and zero backoff.
- Covers: health, auth + refresh rotation + rate limit, validation envelope, upload validation, cleaning, dedupe, idempotent re-import, tenant isolation, enrichment timeout + retry + recovery, retry exhaustion + manual retry, scoring explainability and profiles, draft approval gate, versioning, bulk approve, outbox delivery, idempotency, failure handling, workflow cancel, campaigns, integrations, audit, analytics.
- No frontend automated tests (the UI is checked by build and manual browser checks).

## Demo (100 synthetic leads + failure scenario)

With the API running with `ENRICHMENT_SIMULATE_FAILURE=true ENRICHMENT_FAIL_FIRST_ATTEMPTS=1` and a Celery worker:

```bash
.venv/bin/python backend/scripts/demo_pipeline.py
```

The script registers a demo user, builds a deterministic CSV of 100 valid leads (plus 1 duplicate and 2 invalid rows), uploads it, waits for the workflow to pause for approval, checks the simulated enrichment timeout, retry and recovery, edits a draft, bulk-approves all 100 drafts, waits for delivery and verifies the funnel.

Evidence from the last passing run is in `demo/demo_output.txt`, `demo/demo_run_summary.json` and `demo/demo_leads_100.csv`.

Reset the demo safely: the demo always creates a new user, so nothing is overwritten. To start clean:

```bash
./backend/scripts/smoke_test.sh   # health check helper
psql -U leadflow -d leadflow -c "TRUNCATE users CASCADE;"
```

(`TRUNCATE users CASCADE` deletes all local data. Do not run it against a database you care about.)

## Docker

```bash
cp .env.example .env
docker compose up --build
```

This starts PostgreSQL, Redis, the API (migrations run on start), a Celery worker, Celery beat and an nginx container serving the frontend on <http://127.0.0.1:5173>.

**Not verified locally:** Docker was not installed on the machine used to build this project, so `docker compose up` has not been run. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Project layout

```
backend/
  app/
    core/        config, logging, errors, security (JWT + Argon2), crypto, rate limit, redis, deps
    db/          SQLAlchemy session
    models.py    17 tables
    schemas.py   Pydantic request/response models
    services/    normalization, ingestion, enrichment, scoring, email_generation,
                 email_delivery, outbox, workflow_engine, audit
    api/         auth, leads, imports, scoring, campaigns, drafts, workflows,
                 deliveries, analytics, integrations, audit
    worker.py    Celery app + beat schedule
    tasks.py     workflow.run, outbox.dispatch
  migrations/    Alembic (one initial migration, 17 tables)
  scripts/       demo_pipeline.py, smoke_test.sh
  tests/         pytest suite (26 tests)
frontend/
  src/           React + TS app: 16 pages (including How it works), typed API client, auth context
demo/            demo output, summary, synthetic CSV
docs/            architecture, API, database, workflow engine, integrations,
                 engineering decisions, deployment
```

## Documentation

| Doc | Content |
|---|---|
| [PROJECT_STATUS.md](PROJECT_STATUS.md) | Phase log, current status, acceptance criteria evidence table |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, request flow, design choices |
| [docs/API_REFERENCE.md](docs/API_REFERENCE.md) | All endpoints, payloads, error envelope |
| [docs/DATABASE_DESIGN.md](docs/DATABASE_DESIGN.md) | ER diagram, tables, constraints, indexes |
| [docs/WORKFLOW_ENGINE.md](docs/WORKFLOW_ENGINE.md) | Steps, states, retries, approval resume, outbox |
| [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) | Mock and real adapters, what is verified |
| [docs/ENGINEERING_DECISIONS.md](docs/ENGINEERING_DECISIONS.md) | Trade-offs and alternatives |
| [docs/SECURITY.md](docs/SECURITY.md) | Security layers, live deployment checklist, known limits |
| [docs/LIVE_DEPLOYMENT.md](docs/LIVE_DEPLOYMENT.md) | Vercel live deployment (Neon + Upstash), Render Blueprint, HTTPS, secrets, post-deploy checks |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Local and Docker deployment, env vars |

## Environment variables

All variables are documented in [.env.example](.env.example). The most important:

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | postgres `leadflow` | PostgreSQL connection string |
| `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` | Redis local | Cache, rate limit, broker, results |
| `CELERY_TASK_ALWAYS_EAGER` | `false` | `true` runs tasks inline (no worker) |
| `SECRET_KEY` | — | JWT signing key (32+ chars) |
| `ENCRYPTION_KEY` | — | Optional Fernet key for stored secrets |
| `ENRICHMENT_PROVIDER` | `mock` | `mock` or `generic` |
| `ENRICHMENT_SIMULATE_FAILURE` | `false` | Demo: first N enrichment calls of a run time out |
| `LLM_PROVIDER` | `template` | `template` or `openai` |
| `EMAIL_PROVIDER` | `mock` | `mock`, `smtp` or `gmail` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` | — | SMTP server for real sending (`SMTP_USE_TLS=true` for STARTTLS, `SMTP_USE_SSL=true` for implicit TLS) |
| `EMAIL_FROM_ADDRESS`, `EMAIL_FROM_NAME` | — | Sender shown in sent email |
| `EMAIL_ALLOW_REAL_SEND` | `false` | Must be `true` together with SMTP or Gmail settings |
| `ENVIRONMENT` | `development` | Set `production` on a live server; unsafe configs then fail at startup |
| `ALLOWED_HOSTS` | — | Accepted `Host` headers. Required (no `*`) in production |
| `CORS_ORIGINS` | local dev | Allowed origins. Must be `https://` and no `*` in production |
| `API_RATE_LIMIT_PER_MINUTE` | `600` | General API limit per client IP (`0` disables it) |
| `TRUST_PROXY_HEADERS` | `false` | Set `true` only behind your own reverse proxy |
| `AUTH_RATE_LIMIT_PER_MINUTE` | `20` | Login/register rate limit per IP + email |

## Known limitations

- **Real providers are not live-tested against external services.** The generic HTTP enrichment adapter, the OpenAI-compatible LLM adapter and the Gmail adapter are implemented behind interfaces with mocks, but no real credentials were used. The SMTP sender was verified end-to-end against a local test SMTP server (`tests/test_smtp_email.py`), not a third-party mail provider.
- **Docker is unverified.** Files are included; the local machine had no Docker.
- **Single worker assumption.** Resume/cancel use row updates; no distributed lock is needed at this scale, but two workers could race on the same run under heavy load.
- **Reference data is static.** Industry, country, size and seniority rules are keyword lists, not a paid data source.
- **No frontend automated tests.**
- **Security scope.** Sessions live in `localStorage`, and there is no email verification, password reset, or MFA. See [docs/SECURITY.md](docs/SECURITY.md).
- **`workflow_steps.attempt` counts the first try as 1**, so `attempt 2 of 3` means the second try succeeded after one retry.

## License

Private portfolio project. No license is granted.
