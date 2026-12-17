# Project Status — LeadFlow Intelligence

Last updated: 2026-12-17

## Current state

All 13 phases are implemented, plus follow-up additions (SMTP email provider, How it works page, security hardening). Backend tests pass (57/57). The live demo passes with a real Celery worker and Redis. The frontend builds and shows live data in a browser. Documentation and Docker files are written. Docker itself could not be built on this machine (Docker is not installed).

## Phase log

| Phase | Scope | Status | Evidence |
|---|---|---|---|
| 1 | Workspace, architecture, tooling, `.env.example` | Done | Repo layout, config, `PROJECT_STATUS.md` |
| 2 | Core: config, JSON logging with request IDs, error envelope, security (Argon2 + PyJWT), crypto, Redis, rate limit | Done | `backend/app/core/*`, `test_auth_health.py` |
| 3 | Database: 17 SQLAlchemy models, Alembic migration, indexes, constraints | Done | `backend/app/models.py`, `migrations/versions/c9d0cb61d4f3_initial_schema.py`, live DB has 17 tables |
| 4 | Auth: register, login, refresh rotation, logout, me, profile update, rate limit | Done | `test_auth_health.py` (5 tests), browser login |
| 5 | Ingestion: CSV upload validation, header mapping, cleaning, dedupe, import report, idempotent re-import | Done | `test_ingestion_pipeline.py`, demo (103 rows → 100 leads, 1 dup, 2 invalid) |
| 6 | Enrichment: provider interface, deterministic mock, generic HTTP adapter, fill-only apply, failure simulation | Done | `test_enrichment_scoring.py`, demo attempt 2/3 |
| 7 | Scoring: weighted criteria, explainable breakdown, profiles CRUD, set default, re-score | Done | `test_enrichment_scoring.py`, Scoring page |
| 8 | Email drafts: template generator, optional LLM adapter with untrusted-data guard, versioning | Done | `test_drafts_delivery.py`, `test_workflows_misc.py` |
| 9 | Human approval: approve/reject/bulk approve, edit resets approval, approved snapshot used for sending | Done | `test_drafts_delivery.py` |
| 10 | Delivery: outbox, idempotency, retry/backoff, permanent errors, `unknown` status, Celery tasks + beat | Done | `test_workflows_misc.py`, demo 100 sent |
| 11 | Workflow engine: 9 persisted steps, retries with history, waiting_approval pause, auto resume, retry/cancel APIs | Done | `test_workflows_misc.py`, `test_enrichment_scoring.py`, Workflow detail page |
| 12 | Frontend: 16 React pages (including How it works), typed API client, auth context with token refresh, navigation | Done | `npm run build` passes, browser check of 8 pages with live data; How it works page not yet viewed in browser |
| 13 | Analytics, audit, integrations status, demo script, docs, Docker, GitHub | Done | See below |
| 14 | Follow-ups: SMTP email provider + connection check; How it works page; security hardening (headers, limits, production guards, nginx headers, non-root container) | Done | `test_smtp_email.py`, `test_security.py`, `docs/SECURITY.md`, `npm run build` |
| 15 | Live deployment path and public repo hardening: Render Blueprint (`render.yaml`), `VITE_API_BASE_URL` frontend support, CI secret scan + tests, Dependabot, root `SECURITY.md`, GitHub scanning settings | Done (config written; Render deploy not executed from here) | `render.yaml`, `docs/LIVE_DEPLOYMENT.md`, `.github/workflows/ci.yml`, `SECURITY.md` |
| 16 | Live deployment on Vercel: static frontend, FastAPI function (eager mode), Neon Postgres and Upstash Redis from Vercel Marketplace, migrations applied to Neon | Done (live) | <https://leadflow-intelligence-web.vercel.app>, <https://leadflow-intelligence-api.vercel.app/health/ready>, `frontend/vercel.json`, `backend/vercel.json` |
| 17 | Real email sending: Resend HTTP provider added next to SMTP and Gmail, with connection test and docs. Live site stays in mock mode until a provider key is set | Done (code + tests; live key not set) | `backend/app/services/email_delivery.py`, `backend/tests/test_resend_email.py`, `docs/LIVE_DEPLOYMENT.md` |

## Tests and commands actually run

| Check | Command | Result |
|---|---|---|
| Backend tests | `cd backend && ../.venv/bin/python -m pytest tests -q` | **57 passed** |
| Production mode check | import `app.main` with `ENVIRONMENT=production` and safe settings | `/docs` and `/openapi.json` 404, bad Host 400, HSTS on HTTPS; unsafe CORS fails at startup |
| Migrations | `cd backend && ../.venv/bin/alembic upgrade head` | 17 tables + `alembic_version` |
| Live API | `uvicorn app.main:app` | `/health/live` 200, `/health/ready` `{"status":"ready","database":"up","redis":"up"}` |
| Live worker | `celery -A app.worker.celery_app worker --pool=solo` | `celery@... ready.`; real async execution observed |
| Demo | `.venv/bin/python backend/scripts/demo_pipeline.py` | **exit 0, ALL DEMO CHECKS PASSED** |
| Frontend build | `cd frontend && npm run build` | `tsc -b` + `vite build` passed |
| Dev server | `cd frontend && npm run dev` | 200 on `http://127.0.0.1:5173`, `/health/ready` proxied 200 |
| Browser | Preview tab as `ui-demo@leadflow.demo` | Login form signed in and opened Dashboard (100 leads, avg 79.8, funnel); Leads, Drafts (100 pending), Workflows, Workflow detail (retry history), Scoring, Integrations, Deliveries (100 sent by mock) all loaded live API data |
| Docker | `docker compose up` | **Not run** — Docker is not installed |

## Acceptance criteria (Section 21)

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | The backend starts successfully | **VERIFIED** | `uvicorn` starts; `/health/live` returns 200; `test_health_live_and_ready` |
| 2 | PostgreSQL connects successfully | **VERIFIED** | `/health/ready` database `up`; migration applied; queries and constraints exercised by tests and demo on real PostgreSQL 16 |
| 3 | Redis connects successfully | **VERIFIED** | `/health/ready` redis `up`; Redis used for rate limit, enrichment failure counter and as Celery broker for the live demo |
| 4 | Authentication works | **VERIFIED** | Register/login/me/refresh rotation/logout/rate limit tests; browser session used the real login endpoint |
| 5 | CSV uploads work | **VERIFIED** | Upload validation tests, demo upload of 103 rows, UI import page |
| 6 | Data cleaning works | **VERIFIED** | Header mapping, trimming, email/URL normalization, invalid rows rejected; `test_ingestion_pipeline.py` |
| 7 | Deduplication works | **VERIFIED** | In-file duplicate removed in demo (1 dup); DB unique constraints + tenant-scoped dedupe tests |
| 8 | Enrichment works through at least the mock provider | **VERIFIED** (mock) | Mock provider fills a deterministic company profile; fill-only rule tested; **generic HTTP adapter not live-tested** |
| 9 | Lead scoring works | **VERIFIED** | Explainable breakdown per criterion, priority bands, profiles CRUD, re-score; demo average 79.8 (66 high / 30 medium / 4 low) |
| 10 | Email generation works | **VERIFIED** (template) | 100 drafts generated by template provider; edit + versioning tested; **LLM adapter not live-tested** |
| 11 | Human approval works | **VERIFIED** | Send blocked before approval (409); edit resets approval; bulk approve resumes workflow; 100 approved in demo |
| 12 | Background workflows execute | **VERIFIED** | Real Celery worker + Redis ran the full pipeline twice in live demos; tests use eager mode |
| 13 | Workflow logs persist in PostgreSQL | **VERIFIED** | `workflow_executions` + `workflow_steps` rows with attempts, durations, outputs and retry history shown on the Workflow detail page |
| 14 | Retries work | **VERIFIED** | Simulated enrichment timeout: attempt 1 failed, attempt 2 succeeded; retry history recorded; delivery transient retry test (3 calls) |
| 15 | Failure recovery works | **VERIFIED** | Exhausted workflow fails cleanly, imported data kept, manual `/retry` recovers; permanent delivery error not retried; timeout → `unknown` |
| 16 | Mock email delivery works | **VERIFIED** | 100 delivery records status `sent`, provider `mock`, one delivery per approved draft (idempotent), via outbox worker. Optional SMTP sender verified against a local test SMTP server (`tests/test_smtp_email.py`); external SMTP service not called |
| 17 | Analytics use actual database records | **VERIFIED** | Dashboard numbers matched the database (100 leads, 100 drafted, 100 approved→0 pending, funnel 100 sent after approval); `test_audit_log_and_analytics_after_full_flow` |
| 18 | The frontend communicates with the backend | **VERIFIED** | All API calls in browser returned 200 against the live backend on 8 pages; sign-in through the login form's submit handler created tokens and opened the dashboard with live data |
| 19 | Automated tests pass | **VERIFIED** | 47/47 backend tests pass, including the SMTP delivery and security tests. No frontend automated tests |
| 20 | Docker setup is reproducible | **BLOCKED** | `docker-compose.yml`, backend and frontend Dockerfiles and nginx config are written, but Docker is not installed on this machine, so the build was not verified |
| 21 | Documentation is complete | **VERIFIED** | `README.md`, this file, and 7 docs under `docs/` with Mermaid ER and workflow diagrams |

### Verification types

- **Real-service verification:** PostgreSQL 16, Redis, Celery worker, FastAPI, Vite dev server.
- **Mock-based integration verification:** enrichment, LLM (template), email delivery (mock). SMTP sending is verified against a real local SMTP server started by the test suite. External services and the Gmail API adapter are not verified.
- **Unit/API tests:** pytest suite with FastAPI TestClient and real PostgreSQL test database.

## Bugs found and fixed during verification

| Issue | Root cause | Fix |
|---|---|---|
| Every CSV row marked invalid for header-mapped files | Cleaned rows used original header names as keys | Map to standard field names in `services/ingestion.py` |
| Celery worker crashed with `VersionMismatch` | `redis-py` 5.2.1 is too old for kombu's Redis transport | Pinned `redis==6.4.0` in `requirements.txt` |
| Enrichment overwrote imported industry/country | Provider data replaced non-empty fields | `apply_enrichment` fills only missing fields |
| Simulated timeout failed on every retry | Counter was per company | Counter per workflow run (Redis key `enrich:sim:workflow:{id}`) |
| Outbox sent only 50 of 100 emails | Batch limit was 50 | Limit raised to 500; beat sweep every 10 s added; demo waits for delivery |
| Demo scoring spread too flat (93 high) | Thresholds and keywords too generous | Weights/thresholds tuned; demo shows 66/30/4 |
| Integration test endpoint crashed | Duplicate `note` keyword argument | Merge dict before building `IntegrationStatus` |
| TypeScript build error in Drafts page | Mixed `??` and `||` | Added braces |

## Known limitations

- Docker compose was not run (Docker unavailable).
- The Render Blueprint is written and documented, but no live Render deployment was performed from this machine.
- The Vercel deployment has no Celery worker or beat (`CELERY_TASK_ALWAYS_EAGER=true`). Long workflows run inside one request and stop at the 300 s function timeout.
- The Vercel web and API projects deploy from `main` by manual trigger; auto-deploy on push was not confirmed.
- Generic HTTP enrichment, OpenAI-compatible LLM and Gmail adapters are code-complete but not live-tested.
- SMTP sending is tested against a local test server only. A real mail provider needs `SMTP_HOST`, `SMTP_USERNAME`, `SMTP_PASSWORD` and `EMAIL_ALLOW_REAL_SEND=true`.
- No frontend automated test suite.
- Security limits are listed in `docs/SECURITY.md` (tokens in `localStorage`, no email verification or password reset, no MFA, no dependency scanner in CI).
- Frontend bundle is ~792 kB minified (no code splitting yet).

## Next steps

1. On a machine with Docker: `cp .env.example .env && docker compose up --build` and confirm `/health/ready` and a demo run inside containers.
2. If real providers are wanted: set provider env vars and run an import with `EMAIL_ALLOW_REAL_SEND=true` against a test inbox.
