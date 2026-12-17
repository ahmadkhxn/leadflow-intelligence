# Deployment

## Local development (verified)

Requirements: Python 3.12, Node 20+, PostgreSQL 16, Redis 7.

```bash
cp .env.example .env
# Edit SECRET_KEY (32+ random chars). ENCRYPTION_KEY is optional.

python3.12 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt

# PostgreSQL user and databases (once)
psql -U postgres -c "CREATE USER leadflow WITH PASSWORD 'leadflow';"
psql -U postgres -c "CREATE DATABASE leadflow OWNER leadflow;"
psql -U postgres -c "CREATE DATABASE leadflow_test OWNER leadflow;"

cd backend && ../.venv/bin/alembic upgrade head && cd ..
```

Four terminals:

```bash
# API
cd backend && ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000

# Worker
cd backend && ../.venv/bin/celery -A app.worker.celery_app worker --loglevel=INFO --pool=solo

# Outbox sweep (optional but recommended)
cd backend && ../.venv/bin/celery -A app.worker.celery_app beat --loglevel=INFO

# Frontend
cd frontend && npm install && npm run dev
```

Checks:

```bash
curl -s http://127.0.0.1:8000/health/live
curl -s http://127.0.0.1:8000/health/ready
cd backend && ../.venv/bin/python -m pytest tests -q
```

macOS note: if PostgreSQL is started with `pg_ctl`, set `LC_ALL=en_US.UTF-8` first. Otherwise PostgreSQL 16 can fail with "postmaster became multithreaded during startup".

`--pool=solo` is for macOS and simple local use. On Linux use the default prefork pool.

## Docker

Not verified on the build machine: Docker was not installed, so the images were never built. The files are provided as a deployment recipe.

```bash
cp .env.example .env
docker compose up --build
```

| Service | Image / build | Port | Role |
|---|---|---|---|
| `postgres` | `postgres:16-alpine` | 5432 | Database, volume `pgdata` |
| `redis` | `redis:7-alpine` | 6379 | Broker, results, cache |
| `api` | `./backend` | 8000 | Runs `alembic upgrade head` then uvicorn |
| `worker` | `./backend` | — | Celery worker |
| `beat` | `./backend` | — | Celery beat outbox sweep |
| `frontend` | `./frontend` (nginx) | 5173 → 80 | Serves the SPA, proxies `/api` and `/health` to `api:8000` |

To verify after starting:

```bash
docker compose ps
curl -s http://127.0.0.1:8000/health/ready
curl -s http://127.0.0.1:5173/health/ready
```

Then open <http://127.0.0.1:5173>. To run the demo inside Docker, execute `demo_pipeline.py` from a container or from the host with the API on port 8000.

## Production notes

- Set strong random values for `SECRET_KEY` and `ENCRYPTION_KEY` (Fernet key) and keep `.env` out of version control.
- Set `CORS_ORIGINS` to your real frontend origin.
- Run the API behind a TLS-terminating proxy. Use more than one API worker only with a shared Redis (already required).
- Run one Celery beat instance. Multiple beat processes duplicate the sweep schedule.
- `alembic upgrade head` must run before the new API version starts.
- Keep `EMAIL_ALLOW_REAL_SEND=false` until you have tested with a real inbox you own.
- Logs are JSON on stdout; ship them with your log collector.

## Environment variables

See [.env.example](../.env.example) for every variable. Key ones:

| Group | Variables |
|---|---|
| Core | `APP_NAME`, `ENVIRONMENT`, `DEBUG`, `SECRET_KEY`, `ENCRYPTION_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `REFRESH_TOKEN_EXPIRE_DAYS` |
| Database | `DATABASE_URL` |
| Redis/Celery | `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`, `CELERY_TASK_ALWAYS_EAGER` |
| HTTP | `CORS_ORIGINS`, `LOG_LEVEL`, `MAX_UPLOAD_BYTES`, `MAX_CSV_ROWS`, `AUTH_RATE_LIMIT_PER_MINUTE` |
| Enrichment | `ENRICHMENT_PROVIDER`, `ENRICHMENT_API_URL`, `ENRICHMENT_API_KEY`, `ENRICHMENT_TIMEOUT_SECONDS`, `ENRICHMENT_MAX_ATTEMPTS`, `ENRICHMENT_BACKOFF_SECONDS`, `ENRICHMENT_SIMULATE_FAILURE`, `ENRICHMENT_FAIL_FIRST_ATTEMPTS` |
| LLM | `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_TIMEOUT_SECONDS` |
| Email | `EMAIL_PROVIDER`, `EMAIL_FROM_ADDRESS`, `EMAIL_FROM_NAME`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_USE_TLS`, `SMTP_USE_SSL`, `GMAIL_ACCESS_TOKEN`, `EMAIL_ALLOW_REAL_SEND`, `EMAIL_TIMEOUT_SECONDS`, `EMAIL_MAX_ATTEMPTS` |
| Workflow | `WORKFLOW_STEP_MAX_ATTEMPTS`, `WORKFLOW_RETRY_BACKOFF_SECONDS`, `OUTBOX_POLL_SECONDS` |
| Security | `ALLOWED_HOSTS`, `API_RATE_LIMIT_PER_MINUTE`, `MAX_REQUEST_BYTES`, `TRUST_PROXY_HEADERS` |

`SECRET_KEY` must be at least 32 characters in production. The app refuses weak values outside development and test.

## Live deployment security

Read [SECURITY.md](SECURITY.md) before a live deployment. The short version:

- Set `ENVIRONMENT=production`. The API then turns off `/docs` and `/openapi.json`, checks `Host` headers, sends HSTS on HTTPS, and refuses to start with unsafe CORS, missing `ALLOWED_HOSTS`, `DEBUG=true`, a weak `SECRET_KEY`, or the default database password.
- Set `CORS_ORIGINS=https://your-frontend-domain` and `ALLOWED_HOSTS=your-api-domain,your-frontend-domain`.
- Put TLS in front of the frontend. The nginx config sends `X-Forwarded-Proto`; set `TRUST_PROXY_HEADERS=true` on the API so rate limits use the real client IP.
- Keep Postgres, Redis, and the API port private. The Compose file binds them to `127.0.0.1`.

## Required external credentials

| Service | Needed for | Required by default? |
|---|---|---|
| PostgreSQL | All data | Yes (local service) |
| Redis | Broker, rate limit, cache | Yes (local service) |
| Enrichment API | Real company enrichment | No (mock is default) |
| OpenAI-compatible LLM | AI-written email copy | No (template is default) |
| SMTP server credentials | Real email sending (any provider) | No (mock is default) |
| Gmail access token | Real email sending through the Gmail API | No (mock is default) |

No credential is stored in this repository. `.env` is gitignored.
