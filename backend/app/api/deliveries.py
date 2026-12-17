"""Email delivery records."""
import uuid
from typing import Literal

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.core.deps import CurrentUser, DbSession
from app.core.errors import NotFoundError
from app.models import EmailDeliveryRecord
from app.schemas import DeliveryOut, Page

router = APIRouter(prefix="/deliveries", tags=["deliveries"])


@router.get("", response_model=Page[DeliveryOut])
def list_deliveries(
    user: CurrentUser,
    db: DbSession,
    status: Literal["queued", "sending", "sent", "failed", "unknown"] | None = None,
    draft_id: uuid.UUID | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
) -> Page[DeliveryOut]:
    stmt = select(EmailDeliveryRecord).where(EmailDeliveryRecord.user_id == user.id)
    if status:
        stmt = stmt.where(EmailDeliveryRecord.status == status)
    if draft_id:
        stmt = stmt.where(EmailDeliveryRecord.draft_id == draft_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(EmailDeliveryRecord.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return Page[DeliveryOut](items=[DeliveryOut.model_validate(d) for d in rows], total=total, page=page, page_size=page_size)


@router.get("/{delivery_id}", response_model=DeliveryOut)
def get_delivery(delivery_id: uuid.UUID, user: CurrentUser, db: DbSession) -> DeliveryOut:
    row = db.scalar(select(EmailDeliveryRecord).where(EmailDeliveryRecord.id == delivery_id, EmailDeliveryRecord.user_id == user.id))
    if row is None:
        raise NotFoundError("Delivery record not found")
    return DeliveryOut.model_validate(row)
