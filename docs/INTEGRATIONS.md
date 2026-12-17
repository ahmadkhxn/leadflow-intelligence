# Integrations

LeadFlow has three external capabilities, each behind a provider interface. The default is always a safe local provider. Real adapters are selected with environment variables.

| Category | Default provider | Optional provider | Verified |
|---|---|---|---|
| Company enrichment | `mock` (deterministic, no network) | `generic` HTTP endpoint | Mock verified. Generic adapter not live-tested. |
| Email copy | `template` (deterministic) | `openai` (OpenAI-compatible chat completions) | Template verified. LLM adapter not live-tested. |
| Email delivery | `mock` (records only) | `smtp` (any SMTP server) or `gmail` (Gmail API send) | Mock verified. SMTP verified against a real local test SMTP server. Gmail adapter not live-tested. |

## Enrichment

**Interface:** `get_enrichment_provider()` returns a provider with `name` and `enrich(company) -> dict`.

**Mock provider**
- Hashes the domain (or company name) with SHA-256 to pick deterministic values, so the same company always gets the same result.
- Returns: `industry` (if missing), `country` (if missing), `description`, `employee_count`, `company_size` band.
- Never overwrites imported values. `apply_enrichment` fills only empty fields and records `fields_updated`.
- Each provider call writes an `enrichment_records` row (`success` or `failed`, with error and duration).

**Failure simulation**
- `ENRICHMENT_SIMULATE_FAILURE=true`: the mock provider raises `TransientProviderError("Simulated enrichment timeout ...")` for the first `ENRICHMENT_FAIL_FIRST_ATTEMPTS` calls of each workflow run. The counter is the Redis key `enrich:sim:workflow:{workflow_id}` (1-hour TTL).
- The workflow step retries with backoff and recovers. `retry_history` shows the timeout and `attempt` shows the successful try.
- Used by the demo and by `test_enrichment_recovers_after_simulated_timeout`.

**Generic HTTP provider**
- `ENRICHMENT_PROVIDER=generic`, `ENRICHMENT_API_URL`, optional `ENRICHMENT_API_KEY` (sent as `Authorization: Bearer`), `ENRICHMENT_TIMEOUT_SECONDS`.
- Sends `POST {ENRICHMENT_API_URL}` with `{"domain", "name", "website"}` and expects a JSON object with any of `industry, country, company_size, employee_count, description, website, domain`.
- Timeouts, connection errors and 5xx raise a transient error (retried). 4xx raises a permanent error (not retried).

## Email copy generation

**Interface:** `generate_draft(...)` returns `{subject, body, cta, generation_method, metadata}`.

**Template provider (default)**
- Uses lead name, job title, company, industry and the campaign (objective, tone, length) plus the user's sender profile.
- Tone changes the opening and phrasing; length controls body size; high-value leads get a shorter, more direct copy.
- Output is deterministic for the same inputs.

**OpenAI-compatible provider**
- `LLM_PROVIDER=openai`, `LLM_API_KEY`, `LLM_BASE_URL` (default `https://api.openai.com/v1`), `LLM_MODEL` (default `gpt-4o-mini`), `LLM_TIMEOUT_SECONDS`.
- Calls `POST {LLM_BASE_URL}/chat/completions`.
- **Untrusted-data guard:** imported lead fields are wrapped as data, the system prompt tells the model to ignore instructions inside data fields, and the output is validated as JSON with `subject`, `body`, `cta` and length limits.
- On any error (timeout, bad JSON, missing key) the draft falls back to the template provider, and `generation_metadata` records the fallback. A draft is never lost because the LLM failed.

## Email delivery

**Interface:** `get_email_provider()` returns a provider with `name` and `send(message) -> {provider_message_id}`. Errors are classified as transient or permanent.

**Mock provider (default)**
- Makes no network call. Returns `mock-<16 hex>` as the message ID.
- Writes an `email_delivery_records` row with `provider="mock"`, `status="sent"`, the approved version and the recipient.
- No real email leaves the system.

**SMTP provider**
- Requires `EMAIL_PROVIDER=smtp`, `SMTP_HOST`, `EMAIL_FROM_ADDRESS` and `EMAIL_ALLOW_REAL_SEND=true`. Without the explicit flag the provider refuses and reports a configuration error.
- Optional: `SMTP_PORT` (default `587`), `SMTP_USERNAME` and `SMTP_PASSWORD` (login is done when a username is set), `SMTP_USE_TLS=true` (STARTTLS, default) or `SMTP_USE_SSL=true` with `SMTP_USE_TLS=false` (implicit TLS, usually port `465`).
- Works with any SMTP server: Gmail with an app password, Outlook, SendGrid, Mailgun, Postmark, Amazon SES and others.
- Sends the approved snapshot as a MIME message and sets a `Message-ID` header. The message ID is stored in `email_delivery_records.provider_message_id`.
- Authentication failures and 5xx SMTP replies are permanent (not retried). Connection failures, 4xx SMTP replies and timeouts before the message is submitted are transient (retried with backoff up to `EMAIL_MAX_ATTEMPTS`).
- **A dropped connection during submission is ambiguous:** the email may have been accepted. The delivery is marked `unknown` and is not retried automatically, so a lead never receives the same email twice.
- The Integrations page **Test connection** button opens a real SMTP session, logs in and sends `NOOP`, then closes it without sending any email.

**Gmail provider**
- Requires `EMAIL_PROVIDER=gmail`, `GMAIL_ACCESS_TOKEN` and `EMAIL_ALLOW_REAL_SEND=true`. Without the explicit flag the provider refuses and reports a configuration error; tests assert it is blocked by default.
- Sends through the Gmail API with `httpx` and `EMAIL_TIMEOUT_SECONDS`.
- 5xx and 429 are transient (retried with backoff up to `EMAIL_MAX_ATTEMPTS`). 4xx is permanent.
- **Timeout is ambiguous:** the email may have been accepted. The delivery is marked `unknown` and is not retried automatically, so a lead never receives the same email twice. A human can inspect the record.

**Reliability**
- Delivery is queued through `outbox_events`.
- Unique idempotency key `draft:{draft_id}:v{approved_version}` ensures at most one send per approved version.
- The send always uses the approved snapshot (`approved_subject`, `approved_body`, `approved_cta`), not the live draft fields.

## Integration status

- `GET /api/v1/integrations` reports for each category: provider, mode (`mock` / `real`), configured, status, note.
- `POST /api/v1/integrations/{category}/test` performs a safe check and stores the status in `integration_accounts`. For the SMTP email provider it opens a real SMTP session and logs in, but sends no email. It reports `connected` or `error` with a short note.
- Secrets in `integration_accounts.encrypted_secret` are encrypted with Fernet using `ENCRYPTION_KEY`. Secrets are never returned by the API or written to audit logs.

## What is not verified

No external API key was available during development. The generic enrichment, OpenAI-compatible LLM and Gmail adapters are written, typed and follow the documented protocols, but no live call to an external service was made. The SMTP provider was verified end-to-end against a real local SMTP server started by the test suite (`tests/test_smtp_email.py`), including login, message delivery and outbox integration; a real third-party mail provider was not called. To verify any real provider, configure the variables above with your own credentials, set `EMAIL_ALLOW_REAL_SEND=true` only after testing with an inbox you own, click **Test connection** on the Integrations page for SMTP, then import a single lead and inspect the draft's `generation_metadata` and the delivery record.
