# Engineering Decisions

Each entry states the decision, the alternative, and why the simpler or safer option was chosen.

### 1. Persisted workflow engine instead of Celery chains or a workflow library

**Decision:** A small engine in `services/workflow_engine.py` stores `workflow_executions` and `workflow_steps` and runs steps in order inside one Celery task.

**Alternative:** Celery canvas (`chain`, `chord`), or Temporal/Prefect.

**Why:** A human approval pause can last hours and must survive restarts. Storing step state in PostgreSQL makes pause, resume, retry and cancel simple and inspectable in the UI. A workflow library adds a service to run and learn. At this scale the engine is about 400 lines and has no hidden state.

### 2. One Celery task for a run, with retries inside the step loop

**Decision:** Retries happen inside `run_execution` with `time.sleep(backoff)` between attempts, and each attempt is saved to `retry_history`.

**Alternative:** `task.retry()` per step.

**Why:** The step row is the source of truth. Attempts, errors and durations stay in one place and show in the UI. The trade-off is that a worker thread waits during backoff. Backoff is capped and small (seconds), so this is fine for a portfolio-scale system.

### 3. Synchronous SQLAlchemy and sync endpoint code

**Decision:** Sync SQLAlchemy 2.0 with `psycopg2`, called from async FastAPI endpoints through normal `def` handlers (FastAPI runs them in a thread pool).

**Alternative:** Async SQLAlchemy with `asyncpg`.

**Why:** Celery tasks are synchronous. Using the same sync services in API and worker removes a second data layer and prevents session misuse. The workload is I/O-light in the API (most heavy work is in the worker).

### 4. Enrichment fills only empty fields

**Decision:** `apply_enrichment` never overwrites a non-empty value that came from the CSV.

**Alternative:** Provider data wins.

**Why:** Imported data is what the user provided. Silently replacing it with mock or third-party values destroys trust. Found during testing: the mock provider was replacing the industry and changing scores.

### 5. Failure simulation is per workflow run, not per company

**Decision:** A Redis counter keyed by workflow id fails the first N enrichment calls of a run.

**Alternative:** Fail the first N calls for each company.

**Why:** With per-company counters, a retried step failed again on the same company and never recovered. With a per-run counter, the demo reliably shows attempt 1 failing, attempt 2 recovering, and the enrichment history containing one failed and N successful records.

### 6. Approved snapshot stored on the draft

**Decision:** Approval copies subject, body and CTA into `approved_subject/body/cta` plus `approved_version`.

**Alternative:** Send the current draft fields at send time.

**Why:** The sent email must equal what the human approved. An edit after approval creates a new version, resets status to `pending_approval` and clears the snapshot, so the send step cannot use unapproved text.

### 7. Transactional outbox for email delivery

**Decision:** Approving drafts or resuming a workflow inserts `outbox_events`; a Celery task dispatches them. `celery beat` sweeps pending events every 10 seconds.

**Alternative:** Send directly inside the workflow step.

**Why:** A crash after marking a draft "sending" would lose the send, or a retry could send twice. The outbox separates "decide to send" from "send", and the delivery record's unique idempotency key prevents duplicates. The first live demo showed a batch limit of 50 left half the emails unsent; the limit was raised to 500 and a beat sweep added.

### 8. Ambiguous timeout becomes `unknown`, not `failed`

**Decision:** A timeout during a real provider call sets the delivery and draft to `unknown` and does not auto-retry.

**Alternative:** Treat every timeout as a transient failure and retry.

**Why:** The provider may have accepted the message. Retrying could send the same email twice to a real prospect. A human should check before resending. Mock and connection errors that clearly happen before sending remain `failed` and are retried when transient.

### 9. Deterministic template copy is the default; LLM is optional

**Decision:** `LLM_PROVIDER=template` by default. The LLM adapter wraps lead data as untrusted input and falls back to templates on any error.

**Alternative:** Require an LLM key.

**Why:** The whole pipeline must run offline with no cost, and a portfolio demo must be repeatable. The fallback also means a provider outage degrades quality, not correctness.

### 10. Deduplication keys and review flags

**Decision:** Leads dedupe on lowercased email, then LinkedIn URL, then name + company. Companies dedupe on domain, then normalized name. Fuzzy name matches are flagged `needs_review`.

**Alternative:** Fuzzy matching with automatic merging.

**Why:** Automatic fuzzy merges can join two different companies (for example "North Labs" and "North Lab"). The unique constraint on `(user_id, dedupe_key)` protects the data, and a human reviews flagged rows. Tests cover same-email-different-case duplicates.

### 11. Scoring: explainable weights, versioned profiles

**Decision:** Points per criterion are computed with plain rules and stored in a `breakdown` JSONB. Editing a profile bumps `version`; existing scores keep their snapshot until re-scored.

**Alternative:** A learned model.

**Why:** Founders and interviewers can read why a lead scored 83. There is no training data, and a black box cannot be explained or tested. Versioning keeps history readable after weights change.

### 12. Authentication: short JWT + rotating refresh tokens, Argon2id

**Decision:** 15-minute access token, 7-day refresh token stored as SHA-256 hash, rotated on every refresh. Passwords use Argon2id. Fixed-window Redis rate limit on login and register.

**Alternative:** Server sessions, or long-lived JWTs.

**Why:** Standard for an SPA API. Rotation limits replay: reusing an old refresh token returns 401. Hashing means a database dump does not expose usable tokens.

### 13. Tenant isolation in the query layer

**Decision:** Every user-owned row has `user_id`, and every router query filters on the current user. No row is fetched by id alone.

**Alternative:** PostgreSQL Row-Level Security.

**Why:** Simple, explicit and easy to audit. RLS adds policy migrations and session variables. Tests verify a second user gets 404 or empty results everywhere.

### 14. Unified error envelope and request IDs

**Decision:** All errors return `{"error": {"code", "message", "details"}, "request_id"}`. Every request logs one JSON line with the same request ID.

**Alternative:** FastAPI default `{"detail": ...}`.

**Why:** The frontend shows one clear message for every failure, and support can find the matching log line from the response header `X-Request-ID`.

### 15. Mock CSV uploads and pandas for parsing; PostgreSQL COPY not used

**Decision:** CSV bytes are stored in `import_jobs.raw_content`, parsed with Python's `csv`/pandas in the worker, and each row is validated individually.

**Alternative:** Stream rows directly with `COPY`.

**Why:** A per-row report (invalid row numbers, duplicate flags, header mapping) is a product requirement. The size is capped at 5 MB and 5,000 rows, so an in-memory parse is fine.

### 16. Docker files written but not verified

**Decision:** Provide Dockerfiles, nginx config and compose with health checks and a beat service.

**Alternative:** Skip Docker.

**Why:** Criterion 20 asks for a reproducible Docker setup. The files are complete, but Docker is not installed on the build machine, so this is marked BLOCKED rather than VERIFIED until someone runs `docker compose up --build`.

### 17. Frontend without a UI component library

**Decision:** Tailwind + a small `ui.tsx` component set, React Query, Recharts, lucide icons.

**Alternative:** A full design system (MUI, Ant).

**Why:** Keeps the bundle and dependencies small and the look specific: navy sidebar, warm canvas, serif display headings. React Query removes most manual loading/error state.
