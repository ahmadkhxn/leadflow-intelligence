"""Email approval-aware delivery. Mock provider by default; real sending is blocked unless enabled."""
import base64
import smtplib
import time
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import make_msgid

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, PermanentProviderError, TransientProviderError, ValidationError
from app.core.logging import get_logger
from app.models import AuditLog, EmailDeliveryRecord, EmailDraft, Lead, OutboxEvent
from app.services.normalization import is_valid_email

logger = get_logger(__name__)


class AmbiguousDeliveryError(Exception):
    """The provider may have accepted the message but did not confirm it. Never auto-retry."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class EmailProvider:
    name = "base"

    def send(self, recipient: str, subject: str, body: str) -> str:
        raise NotImplementedError


class MockEmailProvider(EmailProvider):
    name = "mock"

    def send(self, recipient: str, subject: str, body: str) -> str:
        message_id = f"mock-{uuid.uuid4().hex[:16]}"
        logger.info("Mock email delivered", extra={"extra_fields": {"provider": "mock", "recipient": recipient, "message_id": message_id}})
        return message_id


class GmailEmailProvider(EmailProvider):
    name = "gmail"
    endpoint = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"

    def send(self, recipient: str, subject: str, body: str) -> str:
        settings = get_settings()
        if not settings.email_allow_real_send:
            raise PermanentProviderError("Real email sending is disabled. Set EMAIL_ALLOW_REAL_SEND=true to enable it.")
        if not settings.gmail_access_token:
            raise PermanentProviderError("GMAIL_ACCESS_TOKEN is not configured")
        message = EmailMessage()
        message["To"] = recipient
        message["From"] = f"{settings.email_from_name} <{settings.email_from_address}>"
        message["Subject"] = subject
        message.set_content(body)
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        started = time.perf_counter()
        try:
            response = httpx.post(
                self.endpoint,
                headers={"Authorization": f"Bearer {settings.gmail_access_token}", "Content-Type": "application/json"},
                json={"raw": raw},
                timeout=settings.email_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            # The request may have reached Gmail. Do not retry automatically.
            raise AmbiguousDeliveryError(f"Gmail API timed out after {settings.email_timeout_seconds}s; delivery status is unknown") from exc
        except httpx.HTTPError as exc:
            raise TransientProviderError(f"Gmail API request failed before a response: {exc}") from exc
        if response.status_code in (400, 401, 403, 404):
            raise PermanentProviderError(f"Gmail API rejected the message (HTTP {response.status_code})")
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientProviderError(f"Gmail API returned HTTP {response.status_code}")
        try:
            return str(response.json().get("id") or uuid.uuid4().hex)
        except ValueError as exc:
            raise AmbiguousDeliveryError("Gmail API returned a non-JSON response; delivery status is unknown") from exc
        finally:
            logger.info("Gmail send finished", extra={"extra_fields": {"duration_ms": int((time.perf_counter() - started) * 1000)}})


class ResendEmailProvider(EmailProvider):
    """Sends through the Resend HTTP API (https://resend.com)."""

    name = "resend"
    endpoint = "https://api.resend.com/emails"

    def check_config(self) -> None:
        settings = get_settings()
        if not settings.email_allow_real_send:
            raise PermanentProviderError("Real email sending is disabled. Set EMAIL_ALLOW_REAL_SEND=true to enable it.")
        if not settings.resend_api_key:
            raise PermanentProviderError("RESEND_API_KEY is not configured")
        if not settings.email_from_address:
            raise PermanentProviderError("EMAIL_FROM_ADDRESS is not configured")

    def send(self, recipient: str, subject: str, body: str) -> str:
        self.check_config()
        settings = get_settings()
        started = time.perf_counter()
        try:
            response = httpx.post(
                self.endpoint,
                headers={"Authorization": f"Bearer {settings.resend_api_key}", "Content-Type": "application/json"},
                json={
                    "from": f"{settings.email_from_name} <{settings.email_from_address}>",
                    "to": [recipient],
                    "subject": subject,
                    "text": body,
                },
                timeout=settings.email_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            # The request may have reached Resend. Do not retry automatically.
            raise AmbiguousDeliveryError(f"Resend API timed out after {settings.email_timeout_seconds}s; delivery status is unknown") from exc
        except httpx.HTTPError as exc:
            raise TransientProviderError(f"Resend API request failed before a response: {exc}") from exc
        finally:
            logger.info("Resend send finished", extra={"extra_fields": {"duration_ms": int((time.perf_counter() - started) * 1000)}})
        if response.status_code == 429:
            raise TransientProviderError("Resend API returned HTTP 429 (rate limited)")
        if response.status_code >= 500:
            raise TransientProviderError(f"Resend API returned HTTP {response.status_code}")
        if 400 <= response.status_code < 500:
            raise PermanentProviderError(f"Resend API rejected the message (HTTP {response.status_code})")
        if not 200 <= response.status_code < 300:
            raise AmbiguousDeliveryError(f"Resend API returned unexpected HTTP {response.status_code}; delivery status is unknown")
        try:
            data = response.json()
        except ValueError as exc:
            raise AmbiguousDeliveryError("Resend API returned a non-JSON response; delivery status is unknown") from exc
        message_id = str((data.get("id") if isinstance(data, dict) else "") or "")
        if not message_id:
            raise AmbiguousDeliveryError("Resend API response had no message id; delivery status is unknown")
        return message_id


class SMTPEmailProvider(EmailProvider):
    """Sends through any SMTP server (Gmail app password, Outlook, SendGrid, Mailgun, Postmark...)."""

    name = "smtp"

    def check_config(self) -> None:
        settings = get_settings()
        if not settings.email_allow_real_send:
            raise PermanentProviderError("Real email sending is disabled. Set EMAIL_ALLOW_REAL_SEND=true to enable it.")
        if not settings.smtp_host:
            raise PermanentProviderError("SMTP_HOST is not configured")
        if not settings.email_from_address:
            raise PermanentProviderError("EMAIL_FROM_ADDRESS is not configured")

    def open(self) -> smtplib.SMTP:
        """Connect, upgrade to TLS if enabled and log in. Raises on any failure."""
        settings = get_settings()
        if settings.smtp_use_ssl:
            server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=settings.email_timeout_seconds)
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=settings.email_timeout_seconds)
            if settings.smtp_use_tls:
                server.ehlo()
                server.starttls()
                server.ehlo()
        if settings.smtp_username:
            try:
                server.login(settings.smtp_username, settings.smtp_password)
            except smtplib.SMTPAuthenticationError:
                self._close(server)
                raise
            except Exception:
                self._close(server)
                raise
        return server

    @staticmethod
    def _close(server: smtplib.SMTP) -> None:
        try:
            server.quit()
        except Exception:
            try:
                server.close()
            except Exception:
                pass

    def send(self, recipient: str, subject: str, body: str) -> str:
        self.check_config()
        settings = get_settings()
        message = EmailMessage()
        message["To"] = recipient
        message["From"] = f"{settings.email_from_name} <{settings.email_from_address}>"
        message["Subject"] = subject
        message_id = make_msgid(domain=settings.email_from_address.rsplit("@", 1)[-1] or None)
        message["Message-ID"] = message_id
        message.set_content(body)
        started = time.perf_counter()
        try:
            server = self.open()
        except smtplib.SMTPAuthenticationError as exc:
            raise PermanentProviderError(f"SMTP authentication failed (SMTP code {exc.smtp_code})") from exc
        except (smtplib.SMTPException, OSError) as exc:
            # Failed before any message was sent: safe to retry.
            raise TransientProviderError(f"Could not connect to the SMTP server: {type(exc).__name__}") from exc
        try:
            refused = server.send_message(message)
        except smtplib.SMTPRecipientsRefused as exc:
            raise PermanentProviderError("SMTP server refused the recipient") from exc
        except smtplib.SMTPDataError as exc:
            if 400 <= exc.smtp_code < 500:
                raise TransientProviderError(f"SMTP server returned a temporary error (SMTP code {exc.smtp_code})") from exc
            raise PermanentProviderError(f"SMTP server rejected the message (SMTP code {exc.smtp_code})") from exc
        except smtplib.SMTPResponseException as exc:
            if 400 <= exc.smtp_code < 500:
                raise TransientProviderError(f"SMTP server returned a temporary error (SMTP code {exc.smtp_code})") from exc
            raise PermanentProviderError(f"SMTP server rejected the message (SMTP code {exc.smtp_code})") from exc
        except (smtplib.SMTPException, OSError) as exc:
            # The connection dropped during submission: the message may have been accepted.
            raise AmbiguousDeliveryError("SMTP connection dropped during submission; delivery status is unknown") from exc
        else:
            if refused:
                raise PermanentProviderError("SMTP server refused the recipient")
            return message_id
        finally:
            self._close(server)
            logger.info("SMTP send finished", extra={"extra_fields": {"duration_ms": int((time.perf_counter() - started) * 1000)}})


def check_smtp_connection() -> str:
    """Open an SMTP session and log in without sending a message. Returns a safe note."""
    settings = get_settings()
    provider = SMTPEmailProvider()
    provider.check_config()
    try:
        server = provider.open()
    except smtplib.SMTPAuthenticationError as exc:
        raise PermanentProviderError(f"SMTP authentication failed (SMTP code {exc.smtp_code})") from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise TransientProviderError(f"Could not connect to the SMTP server: {type(exc).__name__}") from exc
    try:
        server.noop()
    except (smtplib.SMTPException, OSError) as exc:
        raise TransientProviderError(f"SMTP server did not answer NOOP: {type(exc).__name__}") from exc
    finally:
        provider._close(server)
    return f"Connected and authenticated to {settings.smtp_host}:{settings.smtp_port}. No email was sent."


def check_resend_connection() -> str:
    """Verify the Resend API key by listing domains. Sends no email. Returns a safe note."""
    settings = get_settings()
    if not settings.email_allow_real_send:
        raise PermanentProviderError("Real email sending is disabled. Set EMAIL_ALLOW_REAL_SEND=true to enable it.")
    if not settings.resend_api_key:
        raise PermanentProviderError("RESEND_API_KEY is not configured")
    try:
        response = httpx.get(
            "https://api.resend.com/domains",
            headers={"Authorization": f"Bearer {settings.resend_api_key}"},
            timeout=settings.email_timeout_seconds,
        )
    except httpx.TimeoutException as exc:
        raise TransientProviderError("Resend API timed out during the connection check") from exc
    except httpx.HTTPError as exc:
        raise TransientProviderError(f"Could not reach the Resend API: {type(exc).__name__}") from exc
    if response.status_code in (401, 403):
        raise PermanentProviderError(f"Resend rejected the API key (HTTP {response.status_code})")
    if response.status_code == 429 or response.status_code >= 500:
        raise TransientProviderError(f"Resend API returned HTTP {response.status_code}")
    if response.status_code >= 400:
        raise PermanentProviderError(f"Resend API returned HTTP {response.status_code}")
    verified: list = []
    try:
        data = response.json()
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            verified = [d for d in data["data"] if isinstance(d, dict) and d.get("status") == "verified"]
    except ValueError:
        verified = []
    if verified:
        return f"Connected to Resend. {len(verified)} verified sending domain(s). No email was sent."
    return (
        "Connected to Resend. No verified sending domain yet. Verify a domain, or use onboarding@resend.dev "
        "as EMAIL_FROM_ADDRESS to test sending to your own Resend account email. No email was sent."
    )


def get_email_provider() -> EmailProvider:
    settings = get_settings()
    if settings.email_provider == "gmail":
        return GmailEmailProvider()
    if settings.email_provider == "smtp":
        return SMTPEmailProvider()
    if settings.email_provider == "resend":
        return ResendEmailProvider()
    return MockEmailProvider()


def compose_body(draft: EmailDraft) -> str:
    """Build the message from the approved snapshot. Current edited fields are never used."""
    body = draft.approved_body or ""
    cta = draft.approved_cta or ""
    if cta and cta not in body:
        body = f"{body}\n\n{cta}"
    return body


def queue_draft_for_send(db: Session, draft: EmailDraft, lead: Lead) -> tuple[EmailDeliveryRecord, bool]:
    """Create (or reuse) the delivery record and an outbox event. Returns (record, created_event)."""
    if draft.status not in ("approved", "failed"):
        raise ConflictError(f"Draft must be approved before sending (current status: {draft.status})")
    if draft.approved_version is None or draft.approved_subject is None or draft.approved_body is None:
        raise ConflictError("Draft has no approved snapshot")
    recipient = (lead.contact_email or "").strip().lower()
    if not is_valid_email(recipient):
        raise ValidationError("The lead has no valid email address")

    key = f"draft:{draft.id}:v{draft.approved_version}"
    record = db.scalar(select(EmailDeliveryRecord).where(EmailDeliveryRecord.idempotency_key == key))
    if record is not None:
        if record.status in ("queued", "sending", "sent"):
            return record, False
        if record.status == "unknown":
            raise ConflictError("Delivery status is unknown. Check the provider before sending again.")
        # failed -> explicit retry reuses the same record
        record.status = "queued"
        record.error = None
        record.completed_at = None
    else:
        record = EmailDeliveryRecord(
            user_id=draft.user_id,
            draft_id=draft.id,
            provider=get_email_provider().name,
            recipient=recipient,
            approved_version=draft.approved_version,
            attempt=0,
            idempotency_key=key,
            status="queued",
        )
        db.add(record)
        db.flush()

    draft.status = "queued"
    db.add(OutboxEvent(event_type="email.send", payload={"delivery_id": str(record.id)}, status="pending"))
    db.flush()
    return record, True


def handle_email_send(db: Session, event: OutboxEvent) -> str:
    """Process one email.send outbox event. Returns 'done' or raises TransientProviderError to retry."""
    delivery_id = (event.payload or {}).get("delivery_id")
    if not delivery_id:
        event.error = "Missing delivery_id"
        return "done"
    record = db.get(EmailDeliveryRecord, uuid.UUID(str(delivery_id)))
    if record is None:
        event.error = "Delivery record not found"
        return "done"
    if record.status in ("sent", "unknown"):
        return "done"
    draft = db.get(EmailDraft, record.draft_id)
    lead = db.get(Lead, draft.lead_id) if draft else None
    if draft is None or lead is None:
        record.status = "failed"
        record.error = "Draft or lead no longer exists"
        return "done"
    if draft.approved_version != record.approved_version or draft.approved_subject is None or draft.approved_body is None:
        record.status = "failed"
        record.error = "Approved snapshot mismatch; refusing to send"
        draft.status = "failed"
        return "done"
    if not is_valid_email(record.recipient):
        record.status = "failed"
        record.error = "Invalid recipient address"
        draft.status = "failed"
        return "done"

    record.attempt += 1
    record.status = "sending"
    record.started_at = utcnow()
    record.provider = get_email_provider().name
    draft.status = "sending"
    db.commit()  # make the in-flight state visible

    provider = get_email_provider()
    try:
        message_id = provider.send(record.recipient, draft.approved_subject, compose_body(draft))
    except TransientProviderError as exc:
        record.status = "queued"
        record.error = str(exc)[:1000]
        draft.status = "queued"
        db.add(AuditLog(user_id=draft.user_id, action="email.retry_scheduled", entity_type="email_draft", entity_id=str(draft.id), details={"attempt": record.attempt, "error": str(exc)[:300]}))
        db.commit()
        raise
    except PermanentProviderError as exc:
        record.status = "failed"
        record.error = str(exc)[:1000]
        record.completed_at = utcnow()
        draft.status = "failed"
        db.add(AuditLog(user_id=draft.user_id, action="email.failed", entity_type="email_draft", entity_id=str(draft.id), details={"attempt": record.attempt, "error": str(exc)[:300]}))
        db.commit()
        return "done"
    except AmbiguousDeliveryError as exc:
        record.status = "unknown"
        record.error = str(exc)[:1000]
        record.completed_at = utcnow()
        draft.status = "unknown"
        db.add(AuditLog(user_id=draft.user_id, action="email.unknown", entity_type="email_draft", entity_id=str(draft.id), details={"attempt": record.attempt, "error": str(exc)[:300]}))
        db.commit()
        return "done"

    record.status = "sent"
    record.provider_message_id = message_id
    record.error = None
    record.completed_at = utcnow()
    draft.status = "sent"
    draft.sent_at = utcnow()
    db.add(AuditLog(user_id=draft.user_id, action="email.sent", entity_type="email_draft", entity_id=str(draft.id), details={"provider": provider.name, "message_id": message_id, "attempt": record.attempt, "approved_version": record.approved_version}))
    db.commit()
    return "done"
