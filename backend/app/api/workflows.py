"""Workflow execution endpoints: inspect, retry, resume, cancel."""
import uuid
from typing import Literal

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.core.deps import CurrentUser, DbSession
from app.core.errors import NotFoundError
from app.models import WorkflowExecution
from app.schemas import Page, WorkflowOut, WorkflowSummaryOut
from app.services.workflow_engine import cancel_execution, enqueue_execution, retry_execution, resume_execution

router = APIRouter(prefix="/workflows", tags=["workflows"])


def _get_execution(db, user, execution_id: uuid.UUID) -> WorkflowExecution:
    ex = db.scalar(select(WorkflowExecution).where(WorkflowExecution.id == execution_id, WorkflowExecution.user_id == user.id))
    if ex is None:
        raise NotFoundError("Workflow execution not found")
    return ex


@router.get("", response_model=Page[WorkflowSummaryOut])
def list_workflows(
    user: CurrentUser,
    db: DbSession,
    status: Literal["pending", "running", "waiting_approval", "completed", "failed", "cancelled"] | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> Page[WorkflowSummaryOut]:
    stmt = select(WorkflowExecution).where(WorkflowExecution.user_id == user.id)
    if status:
        stmt = stmt.where(WorkflowExecution.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(WorkflowExecution.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return Page[WorkflowSummaryOut](items=[WorkflowSummaryOut.model_validate(w) for w in rows], total=total, page=page, page_size=page_size)


@router.get("/{execution_id}", response_model=WorkflowOut)
def get_workflow(execution_id: uuid.UUID, user: CurrentUser, db: DbSession) -> WorkflowOut:
    return WorkflowOut.model_validate(_get_execution(db, user, execution_id))


@router.post("/{execution_id}/retry", response_model=WorkflowOut)
def retry_workflow(execution_id: uuid.UUID, user: CurrentUser, db: DbSession) -> WorkflowOut:
    ex = _get_execution(db, user, execution_id)
    retry_execution(db, ex)
    enqueue_execution(ex.id)
    db.expire_all()
    return WorkflowOut.model_validate(_get_execution(db, user, execution_id))


@router.post("/{execution_id}/resume", response_model=WorkflowOut)
def resume_workflow(execution_id: uuid.UUID, user: CurrentUser, db: DbSession) -> WorkflowOut:
    ex = _get_execution(db, user, execution_id)
    resume_execution(db, ex)
    enqueue_execution(ex.id)
    db.expire_all()
    return WorkflowOut.model_validate(_get_execution(db, user, execution_id))


@router.post("/{execution_id}/cancel", response_model=WorkflowOut)
def cancel_workflow(execution_id: uuid.UUID, user: CurrentUser, db: DbSession) -> WorkflowOut:
    ex = _get_execution(db, user, execution_id)
    cancel_execution(db, ex)
    db.expire_all()
    return WorkflowOut.model_validate(_get_execution(db, user, execution_id))
