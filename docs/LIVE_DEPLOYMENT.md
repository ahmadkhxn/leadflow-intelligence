# Live deployment

This guide puts LeadFlow online with HTTPS, managed PostgreSQL and Redis, and no secrets in the repository.

## Live deployment on Vercel

LeadFlow is live on Vercel (Hobby plan):

| Part | URL | Vercel project | Root dir |
|---|---|---|---|
| Frontend (static Vite build) | <https://leadflow-intelligence-web.vercel.app> | `leadflow-intelligence-web` | `frontend` |
| API (FastAPI function) | <https://leadflow-intelligence-api.vercel.app> | `leadflow-intelligence-api` | `backend` |
| PostgreSQL | Neon (Vercel Marketplace, free plan) | — | — |
| Redis | Upstash for Redis (Vercel Marketplace, free plan) | — | — |

How it is wired:

- Both projects deploy from `ahmadkhxn/leadflow-intelligence` branch `main`. Config files: `frontend/vercel.json` and `backend/vercel.json`.
- `backend/app/main.py` is the Vercel entrypoint (`framework: fastapi`). The function runs in region `cle1` (same region as the Neon database) with a 300 s timeout.
- Vercel does not run a Celery worker or beat. The API runs with `CELERY_TASK_ALWAYS_EAGER=true`, so workflows and the outbox run inline in the request. This is fine for a demo, not for real volume.
- The Neon and Upstash integrations add `DATABASE_URL` (pooled) and `REDIS_URL` (`rediss://`) to the API project automatically. `ALLOWED_HOSTS=leadflow-intelligence-api.vercel.app` and `CORS_ORIGINS=https://leadflow-intelligence-web.vercel.app`.
- `VITE_API_BASE_URL=https://leadflow-intelligence-api.vercel.app/api/v1` is set on the web project. The CSP `connect-src` in `frontend/vercel.json` must match this host.
- Email starts in mock mode (`EMAIL_PROVIDER=mock`, `EMAIL_ALLOW_REAL_SEND=false`). Enrichment and LLM use mock/template mode. Real email sending needs Resend, SMTP or Gmail settings; see below.

### Schema migrations

Vercel functions do not run migrations on boot. Run them once from a computer, using the unpooled Neon URL (`DATABASE_URL_UNPOOLED` in the API project env settings):

```bash
cd backend
DATABASE_URL='<neon-unpooled-url>' ../.venv/bin/python -m alembic upgrade head
```

Run this again after any change to `backend/migrations/`.

### Real email sending

The live site stays in mock mode until you set a provider. Resend is the simplest option on Vercel.

**Option A: Resend (recommended for Vercel)**

1. Create an account at <https://resend.com> and create an API key.
2. Add a sending domain in Resend and add the DNS records it shows. Wait until the domain status is **verified**.
3. In the Vercel API project (`leadflow-intelligence-api`) -> Settings -> Environment Variables, add these production variables:

   | Variable | Value |
   |---|---|
   | `EMAIL_PROVIDER` | `resend` |
   | `RESEND_API_KEY` | your Resend API key |
   | `EMAIL_FROM_ADDRESS` | an address on your verified domain, for example `outreach@yourdomain.com` |
   | `EMAIL_FROM_NAME` | your sender name |
   | `EMAIL_ALLOW_REAL_SEND` | `true` |

4. Redeploy the API project.
5. Open **Integrations** in the app and click **Test connection** on Email delivery. It checks the API key and lists domains, and sends no email.
6. Import a small CSV with your own email address as one lead, approve that draft, and confirm the message arrives.

Quick test before you verify a domain: set `EMAIL_FROM_ADDRESS=onboarding@resend.dev`. Resend then allows sending only to the email address of your own Resend account.

**Option B: SMTP**

Set `EMAIL_PROVIDER=smtp`, `SMTP_HOST`, `SMTP_PORT` (587 with STARTTLS, or 465 with `SMTP_USE_SSL=true` and `SMTP_USE_TLS=false`), `SMTP_USERNAME`, `SMTP_PASSWORD`, `EMAIL_FROM_ADDRESS`, and `EMAIL_ALLOW_REAL_SEND=true`. Works with Gmail app passwords, Outlook, SendGrid, Mailgun and Postmark. Some hosts block outbound SMTP ports from serverless functions; if the test fails to connect, use Resend.

**Option C: Gmail API**

Set `EMAIL_PROVIDER=gmail`, `GMAIL_ACCESS_TOKEN`, `EMAIL_FROM_ADDRESS`, and `EMAIL_ALLOW_REAL_SEND=true`. Gmail access tokens expire after about one hour, so this needs a refresh flow for long use.

Safety rules that stay on for every provider: an approved snapshot is sent, a timeout or dropped connection marks the delivery `unknown` and does not auto-retry, and attacker-supplied lead data is never used as a sender address.

### Limits to know

- No Celery worker or beat. Long workflows run inside one request and stop at the 300 s function timeout. A 100-lead import and send takes about 10 s.
- Neon free plan: one project, small storage, scale-to-zero (cold start after idle time). Upstash free plan: small request quota.
- Vercel Hobby plan is for non-commercial use.
- When you add a custom domain, add it to `ALLOWED_HOSTS` and `CORS_ORIGINS`, rebuild the web project, and update `connect-src` in `frontend/vercel.json`.

## Alternative: Render Blueprint

The repository has a [`render.yaml`](../render.yaml) Blueprint. It defines:

| Resource | Type | Notes |
|---|---|---|
| `leadflow-db` | Render Postgres | Private network only (`ipAllowList: []`) |
| `leadflow-kv` | Render Key Value (Redis) | Private network only |
| `leadflow-api` | Docker web service | Runs `alembic upgrade head` then uvicorn on `$PORT` |
| `leadflow-worker` | Docker background worker | Celery worker (paid instance) |
| `leadflow-beat` | Docker background worker | Celery beat outbox sweep (paid instance) |
| `leadflow-web` | Static site | Vite build, SPA rewrite, CSP and security headers |

Render gives every service a public **https://** URL and a valid certificate. No server setup is needed.

### Why Render instead of Vercel?

The full pipeline uses a long-running Celery worker, Celery beat, PostgreSQL and Redis. The Vercel deployment above uses eager mode, so it has no worker. Render runs the API in a container and can run the worker and beat as separate services. Render deploys all parts from one repository.

### Cost and limits to know

Render's free plan:
- Free web services **spin down after idle time**. The first request after that is slow (cold start).
- Free Postgres **expires 30 days after creation** (1 GB, one per workspace).
- Free Key Value is small and in memory only.
- Background workers (worker and beat) need a **paid instance**. The Blueprint uses the smallest paid plan for them.
- Outbound SMTP port 25 is blocked on Render. Use port 587 or 465 (the SMTP provider supports both).

**Zero-cost demo option:** delete the `leadflow-worker` and `leadflow-beat` services from `render.yaml` and add `CELERY_TASK_ALWAYS_EAGER` with value `"true"` to the API service env vars. Workflows and the outbox then run inline in the API process. This is fine for a demo, not for real volume.

## Step-by-step

1. Push this repository to GitHub (already done at `https://github.com/ahmadkhxn/leadflow-intelligence`).
2. Create a free Render account at <https://dashboard.render.com/register> and connect GitHub.
3. In the Render dashboard choose **New -> Blueprint**, pick the `leadflow-intelligence` repo, and apply `render.yaml`.
4. Render asks for the values marked `sync: false`. Use your real service URLs once Render shows the names (they are usually the service names plus `.onrender.com`):

   | Variable | Service(s) | Example value |
   |---|---|---|
   | `ALLOWED_HOSTS` | api, worker, beat | `leadflow-api.onrender.com` |
   | `CORS_ORIGINS` | api, worker, beat | `https://leadflow-web.onrender.com` |
   | `VITE_API_BASE_URL` | web (static) | `https://leadflow-api.onrender.com/api/v1` |

   If a name is already taken, Render adds a suffix. Copy the real host names from the dashboard.
5. Wait for the builds. The API start command runs `alembic upgrade head`, so tables are created on first boot.
6. If the API host name is not `leadflow-api.onrender.com`, open `leadflow-web` -> Headers in Render and change the `connect-src` entry in the Content-Security-Policy header to your real API origin (`https://<api-host>`).
7. Optional: add a custom domain to each service in Render. TLS is automatic. If you add one, add it to `ALLOWED_HOSTS` and `CORS_ORIGINS`, and rebuild `leadflow-web` with the new `VITE_API_BASE_URL`.
8. Optional: add `ENCRYPTION_KEY` (a Fernet key) as a secret env var on the API and worker to encrypt stored integration secrets with a stable key. Generate one with:
   `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`

### What Render creates as secrets

- `SECRET_KEY` is generated by Render (`generateValue: true`) and is never in Git.
- `DATABASE_URL` and `REDIS_URL` are injected from the managed services. They are not in Git.
- Provider keys (SMTP, Gmail, LLM, enrichment) are **not set** by the Blueprint. Mock providers stay active and `EMAIL_ALLOW_REAL_SEND=false`. Add real keys only in the Render dashboard env settings, one service at a time, and test with an inbox you own first.

## After the first deploy: checks

Run these from your computer with your real host names:

```bash
# 1. API is alive and the database and Redis are up
curl -s https://<api-host>/health/ready
# expect: {"status":"ready","checks":{"database":"up","redis":"up"}}

# 2. API docs are off in production
curl -s -o /dev/null -w "%{http_code}\n" https://<api-host>/docs
# expect: 404

# 3. Security headers and HSTS are on
curl -sI https://<api-host>/health/live | grep -iE "strict-transport|content-type-options|x-frame|cache-control"

# 4. Unknown Host is rejected
curl -s -o /dev/null -w "%{http_code}\n" -H "Host: evil.example" https://<api-host>/health/live
# expect: 400

# 5. Frontend loads
curl -s -o /dev/null -w "%{http_code}\n" https://<web-host>/
# expect: 200
```

Then open the frontend in a browser, register a real account with a strong password, import `demo/demo_leads_100.csv`, check the draft queue, approve all, and confirm deliveries reach `sent` (mock provider).

## Protecting keys and the deployment

These controls are in place; see [SECURITY.md](SECURITY.md) for the full list.

- **No secrets in Git.** `.env` is gitignored and excluded from Docker builds. Only `.env.example` with empty values is committed. Live values live in Vercel or Render env settings.
- **CI secret scan (ready to enable).** The workflow is in `ci/ci.yml`. It fails if a `.env` file is tracked or a string looks like a key, and it runs backend tests and the frontend build. GitHub needs a token with the `workflow` scope to push files under `.github/workflows/`. To turn it on (once): `gh auth refresh -s workflow`, then `git mv ci/ci.yml .github/workflows/ci.yml && git commit -m "Enable CI" && git push`.
- **GitHub protections.** Secret scanning and push protection are enabled on the repository, with Dependabot alerts and security updates. `SECURITY.md` tells researchers to report privately, not in public issues.
- **Production guards.** `ENVIRONMENT=production` turns off `/docs` and `/openapi.json`, rejects unknown `Host` headers, sends HSTS, requires HTTPS CORS origins, and refuses to start with weak secrets or the default database password.
- **Rate limits and body limits.** Login, register, refresh and the general API have per-IP limits. Request bodies are capped (1 MB, 5 MB for CSV).
- **Data services are private.** Render Postgres and Key Value have no public IPs. In local Docker Compose they bind to `127.0.0.1` only.
- **Mock email stays on.** Real sending requires `EMAIL_ALLOW_REAL_SEND=true` and cleared test steps. Timeouts never auto-retry, so a lead cannot get the same email twice.
- **Rotate on exposure.** If a key is exposed, revoke it at the provider first, then clean history and redeploy.

### Remaining risks (be honest)

- No system is unhackable. This app reduces common risks but is not a bank-grade product.
- Tokens are in browser `localStorage`. A strict CSP lowers XSS risk, but `HttpOnly` cookies would be stronger for high-value data.
- There is no email verification, password reset, or multi-factor login yet.
- Render's free Postgres expires after 30 days. Do not put data you need to keep on a free database without a backup.
- The Blueprint was checked for YAML validity, but it was **not deployed** from this machine (no Render account was connected here). Watch the first deploy and report the exact build logs if a step fails.

## Alternative hosts

- **Any VPS with Docker Compose:** copy the repo, create `.env` from `.env.example` with strong values and `ENVIRONMENT=production`, set `ALLOWED_HOSTS` and `CORS_ORIGINS`, put Caddy or nginx with Let's Encrypt TLS in front, and run `docker compose up -d --build`. Keep ports 5432, 6379 and 8000 closed in the firewall. The included `frontend/nginx.conf` already sets CSP and security headers.
- **Fly.io / Railway / Google Cloud Run:** the backend Dockerfile works there. Add managed Postgres and Redis, run the worker and beat as separate processes, and use the same environment variables as above.
