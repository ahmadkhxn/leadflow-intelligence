"""Outbox dispatcher: reliable, retryable delivery of queued events."""
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import TransientProviderError
from app.core.logging import get_logger
from app.db.session import SessionLocal
from app.models import OutboxEvent
from app.services.email_delivery import handle_email_send

logger = get_logger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def process_outbox(db: Session | None = None, limit: int = 500) -> dict[str, int]:
    """Publish due outbox events. Safe to call repeatedly and from multiple workers."""
    settings = get_settings()
    own_session = db is None
    db = db or SessionLocal()
    stats = {"processed": 0, "retried": 0, "failed": 0}
    try:
        for _ in range(limit):
            now = _utcnow()
            event = db.scalar(
                select(OutboxEvent)
                .where(OutboxEvent.status == "pending", OutboxEvent.available_at <= now)
                .order_by(OutboxEvent.created_at.asc())
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if event is None:
                db.commit()
                break
            try:
                if event.event_type == "email.send":
                    handle_email_send(db, event)
                else:
                    event.error = f"Unknown event type: {event.event_type}"
                    event.status = "failed"
                    event.published_at = _utcnow()
                    stats["failed"] += 1
                    db.commit()
                    continue
                event.status = "published"
                event.published_at = _utcnow()
                event.error = None
                db.commit()
                stats["processed"] += 1
            except TransientProviderError as exc:
                event.attempts += 1
                event.error = str(exc)[:1000]
                if event.attempts >= settings.email_max_attempts:
                    event.status = "failed"
                    event.published_at = _utcnow()
                    stats["failed"] += 1
                else:
                    delay = settings.workflow_retry_backoff_seconds * (2 ** (event.attempts - 1))
                    event.available_at = _utcnow() + timedelta(seconds=delay)
                    event.status = "pending"
                    stats["retried"] += 1
                db.commit()
            except Exception as exc:  # unexpected: do not lose the event
                db.rollback()
                event = db.get(OutboxEvent, event.id)
                if event is not None:
                    event.attempts += 1
                    event.error = f"{type(exc).__name__}: {str(exc)[:500]}"
                    if event.attempts >= settings.email_max_attempts:
                        event.status = "failed"
                        event.published_at = _utcnow()
                        stats["failed"] += 1
                    else:
                        event.available_at = _utcnow() + timedelta(seconds=settings.workflow_retry_backoff_seconds)
                    db.commit()
            finally:
                if own_session:
                    db.expire_all()
        return stats
    finally:
        if own_session:
            db.close()


def enqueue_outbox_dispatch(db: Session) -> None:
    """Ask Celery to dispatch due outbox events; runs inline in eager mode."""
    settings = get_settings()
    pending = db.scalar(select(OutboxEvent.id).where(OutboxEvent.status == "pending").limit(1))
    if pending is None:
        return
    if settings.celery_task_always_eager:
        process_outbox()
    else:
        from app.tasks import dispatch_outbox_task

        dispatch_outbox_task.delay()
