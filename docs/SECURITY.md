# Security

LeadFlow has a security layer in the API, the workflow engine, and the frontend. This page lists what is in place, what you must set for a live deployment, and what is not covered yet.

## What is in place

### Accounts and sessions
- Passwords are hashed with **Argon2** (`argon2-cffi`). Plain passwords are never stored or logged.
- Access tokens are short-lived JWTs (15 minutes by default) signed with `SECRET_KEY` (HS256 only).
- Refresh tokens are random, stored only as SHA-256 hashes, expire after 7 days, and **rotate on every use**. A replayed old token is rejected.
- Logout revokes the refresh token on the server.
- Login returns the same message and does the same hash work for an unknown email and a wrong password, so timing and errors do not reveal which accounts exist.
- Every query is filtered by `user_id`. A user cannot read or change another user's leads, drafts, campaigns, workflows, or imports. Tests cover cross-tenant access on the main resources.

### Request protection
- Every request body has a size limit (`MAX_REQUEST_BYTES`, 1 MB). CSV uploads use `MAX_UPLOAD_BYTES` (5 MB), must end in `.csv`, must decode as text, must not contain NUL bytes, and must stay under `MAX_CSV_ROWS`.
- Input is validated by Pydantic schemas. SQL access uses SQLAlchemy with bound parameters.
- Error responses use one envelope and never include stack traces or secrets.
- Logs include a request ID, method, path, status, and duration. Passwords, tokens, and API keys are not logged. Integration secrets are encrypted with Fernet when `ENCRYPTION_KEY` is set and are never returned by the API.

### HTTP headers
The API sets these headers on every response:
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `Referrer-Policy: no-referrer`
- `Permissions-Policy: camera=(), microphone=(), geolocation=()`
- `Cross-Origin-Opener-Policy: same-origin`
- `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` on API and health replies
- `Cache-Control: no-store` on API and health replies
- `Strict-Transport-Security` on HTTPS requests in production

The nginx frontend config sets a strict Content-Security-Policy for the single-page app (`script-src 'self'`, no third-party origins, no framing), plus `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `HSTS`, and `server_tokens off`.

### Rate limits
- Login, register, and refresh have separate Redis backed limits per IP (and per email for login). Default: 20 per minute.
- All `/api/v1` routes share a general limit per client IP (`API_RATE_LIMIT_PER_MINUTE`, default 600, set `0` to disable).
- `X-Forwarded-For` is used only when `TRUST_PROXY_HEADERS=true`, so a client cannot fake its IP on a direct connection.
- If Redis is down, limits fail open. This keeps the app usable but removes brute-force protection until Redis returns.

### Production startup guards
With `ENVIRONMENT=production`, the app **refuses to start** when:
- `CORS_ORIGINS` is empty, contains `*`, or uses `http://`
- `ALLOWED_HOSTS` is empty or contains `*`
- `DEBUG=true`
- `SECRET_KEY` has fewer than 10 different characters or starts with `change-me`
- `DATABASE_URL` still uses the default `leadflow:leadflow` password

In production, `/docs` and `/openapi.json` are turned off, and `TrustedHostMiddleware` rejects requests with unknown `Host` headers.

### Real sending safety
- Email sending is mocked by default. Real SMTP or Gmail sending needs both a provider setting and `EMAIL_ALLOW_REAL_SEND=true`.
- Only the saved approved email copy is sent.
- One delivery per approved draft version, with idempotency keys, so a lead never gets the same email twice.
- An unclear send result (timeout or dropped connection) is marked `unknown` and is not retried automatically.

### Containers
- Backend image runs as a non-root user (`app`).
- Docker Compose binds PostgreSQL, Redis, and the API only to `127.0.0.1`, so they are not reachable from the network.
- Frontend nginx is the only public port and proxies `/api` to the API.

## Live deployment checklist

1. Set `ENVIRONMENT=production`.
2. Set a random `SECRET_KEY` (32+ characters, e.g. `openssl rand -hex 32`) and an `ENCRYPTION_KEY` (`Fernet.generate_key()`).
3. Set `CORS_ORIGINS=https://your-frontend-domain` and `ALLOWED_HOSTS=your-api-domain,your-frontend-domain`.
4. Change the PostgreSQL password and put it in `DATABASE_URL`. Do not publish database or Redis ports.
5. Terminate TLS at a reverse proxy or load balancer in front of the frontend and API. Forward `X-Forwarded-Proto https`. Set `TRUST_PROXY_HEADERS=true` on the API so rate limits see the real client IP and HSTS is sent.
6. Keep `DEBUG=false`. Keep `EMAIL_ALLOW_REAL_SEND=false` until you tested sending to an inbox you own.
7. Store `.env` outside the repository and restrict access. Never commit real keys.
8. Run `pytest -q` before deploy. Back up PostgreSQL and keep Redis private (it is used as the Celery broker).
9. Optional next layer: put a CDN or WAF in front and restrict `/health/*` to your monitor.

## Known limits

- Access and refresh tokens are stored in browser `localStorage`. This keeps the API simple, but an XSS bug could read them. The strict CSP on the frontend lowers that risk. For higher-risk deployments, move sessions to `HttpOnly` cookies with CSRF protection.
- There is no email verification, password reset, multi-factor login, or account lockout beyond the rate limits.
- There is one role (the workspace owner). There are no admin or team roles.
- The rate limiter is a fixed window in Redis. It is simple and adequate here, but not a distributed sliding-window limiter.
- No automated dependency scanner runs in CI. Run `pip-audit` and `npm audit` before a real launch.
- The SMTP connection uses STARTTLS or SSL, but no live external provider was called with real credentials.
- Docker images were not built here, because Docker is not installed on this machine.

## Verification

- `backend/tests/test_security.py` covers security headers, the general API rate limit, proxy header trust, body size limit, allowed-host filtering, production config guards, and the equal login error for unknown emails.
- A production import check confirmed: docs and OpenAPI return 404, unknown Host returns 400, and HSTS is sent on HTTPS.
