"""Celery application. Tasks run inline when CELERY_TASK_ALWAYS_EAGER is true."""
from celery import Celery

from app.core.config import get_settings

_settings = get_settings()

celery_app = Celery(
    "leadflow",
    broker=_settings.broker_url,
    backend=_settings.result_backend,
    include=["app.tasks"],
)
celery_app.conf.update(
    task_always_eager=_settings.celery_task_always_eager,
    task_eager_propagates=True,
    broker_connection_retry_on_startup=True,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    # Safety net: sweep pending outbox events periodically (run `celery beat` next to the worker).
    beat_schedule={
        "outbox-sweep": {"task": "outbox.dispatch", "schedule": 10.0},
    },
)
