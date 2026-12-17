"""Read-only audit log for the current user."""
from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.core.deps import CurrentUser, DbSession
from app.models import AuditLog
from app.schemas import AuditLogOut, Page

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("", response_model=Page[AuditLogOut])
def list_audit_logs(
    user: CurrentUser,
    db: DbSession,
    action: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> Page[AuditLogOut]:
    stmt = select(AuditLog).where(AuditLog.user_id == user.id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return Page[AuditLogOut](items=[AuditLogOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)
