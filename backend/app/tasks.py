"""Celery tasks. Keep tasks thin: all logic lives in services."""
import uuid

from app.services.outbox import process_outbox
from app.services.workflow_engine import run_execution
from app.worker import celery_app


@celery_app.task(name="workflows.run")
def run_workflow_task(execution_id: str) -> None:
    run_execution(uuid.UUID(execution_id))


@celery_app.task(name="outbox.dispatch")
def dispatch_outbox_task() -> dict:
    return process_outbox()
