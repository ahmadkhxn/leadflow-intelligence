"""Email drafts: review, edit, approve, reject, send and bulk approve."""
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser, DbSession
from app.core.errors import AppError, ConflictError, NotFoundError, ValidationError
from app.models import AuditLog, Campaign, Company, EmailDeliveryRecord, EmailDraft, EmailDraftVersion, Lead, LeadScore, User, WorkflowExecution
from app.schemas import (
    BulkApproveRequest,
    BulkApproveResponse,
    DeliveryOut,
    DraftOut,
    DraftUpdate,
    DraftVersionOut,
    Page,
    RejectRequest,
)
from app.services import audit
from app.services.email_delivery import queue_draft_for_send
from app.services.outbox import enqueue_outbox_dispatch
from app.services.workflow_engine import enqueue_execution, maybe_resume_after_decision

router = APIRouter(prefix="/drafts", tags=["drafts"])

EDITABLE_STATUSES = {"pending_approval", "approved", "rejected", "failed"}
LOCKED_STATUSES = {"queued", "sending", "sent", "unknown"}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _get_draft(db: Session, user: User, draft_id: uuid.UUID) -> EmailDraft:
    draft = db.scalar(select(EmailDraft).where(EmailDraft.id == draft_id, EmailDraft.user_id == user.id))
    if draft is None:
        raise NotFoundError("Draft not found")
    return draft


def serialize_draft(db: Session, draft: EmailDraft, *, details: bool = False) -> DraftOut:
    lead = db.get(Lead, draft.lead_id)
    company = db.get(Company, lead.company_id) if lead else None
    score = None
    if lead is not None:
        score = db.scalar(select(LeadScore).where(LeadScore.lead_id == lead.id, LeadScore.user_id == draft.user_id).order_by(LeadScore.created_at.desc()).limit(1))
    data: dict[str, Any] = dict(
        id=draft.id,
        lead_id=draft.lead_id,
        campaign_id=draft.campaign_id,
        subject=draft.subject,
        body=draft.body,
        cta=draft.cta,
        status=draft.status,
        generation_method=draft.generation_method,
        generation_metadata=draft.generation_metadata,
        version=draft.version,
        approved_version=draft.approved_version,
        approved_subject=draft.approved_subject,
        approved_body=draft.approved_body,
        approved_cta=draft.approved_cta,
        approved_at=draft.approved_at,
        rejected_at=draft.rejected_at,
        sent_at=draft.sent_at,
        created_at=draft.created_at,
        updated_at=draft.updated_at,
        lead_name=lead.contact_name if lead else "",
        lead_email=lead.contact_email if lead else None,
        lead_title=lead.job_title if lead else None,
        company_name=company.name if company else "",
        score=score.score if score else None,
        priority=score.priority if score else None,
    )
    if details:
        versions = db.scalars(select(EmailDraftVersion).where(EmailDraftVersion.draft_id == draft.id).order_by(EmailDraftVersion.version.desc())).all()
        deliveries = db.scalars(select(EmailDeliveryRecord).where(EmailDeliveryRecord.draft_id == draft.id).order_by(EmailDeliveryRecord.created_at.desc())).all()
        data["versions"] = [DraftVersionOut.model_validate(v) for v in versions]
        data["deliveries"] = [DeliveryOut.model_validate(d) for d in deliveries]
    return DraftOut(**data)


def _apply_approval(db: Session, user: User, draft: EmailDraft) -> bool:
    """Approve a draft. Returns True if the state changed."""
    if draft.status == "approved":
        return False
    if draft.status not in EDITABLE_STATUSES:
        return False
    draft.status = "approved"
    draft.approved_version = draft.version
    draft.approved_subject = draft.subject
    draft.approved_body = draft.body
    draft.approved_cta = draft.cta
    draft.approved_at = _utcnow()
    draft.approved_by_id = user.id
    draft.rejected_at = None
    audit.record_audit(db, user_id=user.id, action="draft.approved", entity_type="email_draft", entity_id=draft.id, details={"version": draft.version, "approved_version": draft.version})
    return True


def _resume_waiting(db: Session, user_id: uuid.UUID) -> list[uuid.UUID]:
    """Mark waiting workflows with no pending drafts as pending. Returns ids to run."""
    to_resume = maybe_resume_after_decision(db, user_id)
    resumed: list[uuid.UUID] = []
    for ex_id in to_resume:
        ex = db.get(WorkflowExecution, ex_id)
        if ex is not None and ex.status == "waiting_approval":
            ex.status = "pending"
            audit.record_audit(db, user_id=user_id, action="workflow.resumed", entity_type="workflow_execution", entity_id=ex.id)
            resumed.append(ex_id)
    if resumed:
        db.commit()
    return resumed


def _run_resumed(ids: list[uuid.UUID]) -> None:
    for ex_id in ids:
        enqueue_execution(ex_id)


@router.get("", response_model=Page[DraftOut])
def list_drafts(
    user: CurrentUser,
    db: DbSession,
    status: Literal["pending_approval", "approved", "rejected", "queued", "sending", "sent", "failed", "unknown"] | None = None,
    campaign_id: uuid.UUID | None = None,
    priority: Literal["high", "medium", "low"] | None = None,
    search: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
) -> Page[DraftOut]:
    stmt = select(EmailDraft).where(EmailDraft.user_id == user.id)
    if status:
        stmt = stmt.where(EmailDraft.status == status)
    if campaign_id:
        stmt = stmt.where(EmailDraft.campaign_id == campaign_id)
    rows = db.scalars(stmt.order_by(EmailDraft.created_at.desc())).all()

    latest_scores: dict[uuid.UUID, LeadScore] = {}
    for score in db.scalars(select(LeadScore).where(LeadScore.user_id == user.id).order_by(LeadScore.created_at.desc())).all():
        latest_scores.setdefault(score.lead_id, score)
    leads = {l.id: l for l in db.scalars(select(Lead).where(Lead.user_id == user.id)).all()}
    companies = {c.id: c for c in db.scalars(select(Company).where(Company.user_id == user.id)).all()}
    term = (search or "").strip().lower()

    filtered: list[EmailDraft] = []
    for draft in rows:
        lead = leads.get(draft.lead_id)
        company = companies.get(lead.company_id) if lead else None
        if priority:
            score = latest_scores.get(draft.lead_id)
            if score is None or score.priority != priority:
                continue
        if term:
            haystack = " ".join(filter(None, [draft.subject, lead.contact_name if lead else "", lead.contact_email if lead else "", company.name if company else ""])).lower()
            if term not in haystack:
                continue
        filtered.append(draft)

    total = len(filtered)
    start = (page - 1) * page_size
    items = [serialize_draft(db, d) for d in filtered[start:start + page_size]]
    return Page[DraftOut](items=items, total=total, page=page, page_size=page_size)


@router.get("/{draft_id}", response_model=DraftOut)
def get_draft(draft_id: uuid.UUID, user: CurrentUser, db: DbSession) -> DraftOut:
    return serialize_draft(db, _get_draft(db, user, draft_id), details=True)


@router.patch("/{draft_id}", response_model=DraftOut)
def update_draft(draft_id: uuid.UUID, payload: DraftUpdate, user: CurrentUser, db: DbSession) -> DraftOut:
    draft = _get_draft(db, user, draft_id)
    if draft.status in LOCKED_STATUSES:
        raise ConflictError(f"Draft cannot be edited while its status is '{draft.status}'")
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("subject") is not None:
        draft.subject = updates["subject"].strip()
    if updates.get("body") is not None:
        draft.body = updates["body"].strip()
    if "cta" in updates and updates["cta"] is not None:
        draft.cta = updates["cta"].strip()
    # Any edit produces a new version and invalidates the previous approval.
    draft.version += 1
    draft.status = "pending_approval"
    draft.approved_version = None
    draft.approved_subject = None
    draft.approved_body = None
    draft.approved_cta = None
    draft.approved_by_id = None
    draft.approved_at = None
    draft.rejected_at = None
    db.add(EmailDraftVersion(
        draft_id=draft.id,
        version=draft.version,
        subject=draft.subject,
        body=draft.body,
        cta=draft.cta,
        generation_method="manual",
        created_by_id=user.id,
        note=f"Edited by user (previous status was editable)",
    ))
    audit.record_audit(db, user_id=user.id, action="draft.edited", entity_type="email_draft", entity_id=draft.id, details={"version": draft.version, "fields": sorted(updates.keys())})
    db.commit()
    db.refresh(draft)
    return serialize_draft(db, draft, details=True)


@router.post("/{draft_id}/approve", response_model=DraftOut)
def approve_draft(draft_id: uuid.UUID, user: CurrentUser, db: DbSession) -> DraftOut:
    draft = _get_draft(db, user, draft_id)
    if draft.status in LOCKED_STATUSES:
        raise ConflictError(f"Draft cannot be approved while its status is '{draft.status}'")
    changed = _apply_approval(db, user, draft)
    db.commit()
    resumed = _resume_waiting(db, user.id) if changed else []
    _run_resumed(resumed)
    db.expire_all()
    draft = _get_draft(db, user, draft_id)
    return serialize_draft(db, draft, details=True)


@router.post("/{draft_id}/reject", response_model=DraftOut)
def reject_draft(draft_id: uuid.UUID, user: CurrentUser, db: DbSession, payload: RejectRequest | None = None) -> DraftOut:
    draft = _get_draft(db, user, draft_id)
    if draft.status in LOCKED_STATUSES:
        raise ConflictError(f"Draft cannot be rejected while its status is '{draft.status}'")
    if draft.status == "rejected":
        return serialize_draft(db, draft, details=True)
    previous = draft.status
    draft.status = "rejected"
    draft.rejected_at = _utcnow()
    draft.approved_version = None
    draft.approved_subject = None
    draft.approved_body = None
    draft.approved_cta = None
    draft.approved_by_id = None
    draft.approved_at = None
    audit.record_audit(db, user_id=user.id, action="draft.rejected", entity_type="email_draft", entity_id=draft.id, details={"previous_status": previous, "reason": (payload.reason if payload else None)})
    db.commit()
    resumed = _resume_waiting(db, user.id)
    _run_resumed(resumed)
    db.expire_all()
    draft = _get_draft(db, user, draft_id)
    return serialize_draft(db, draft, details=True)


@router.post("/{draft_id}/send", response_model=DraftOut)
def send_draft(draft_id: uuid.UUID, user: CurrentUser, db: DbSession) -> DraftOut:
    draft = _get_draft(db, user, draft_id)
    if draft.status not in ("approved", "failed"):
        raise ConflictError(f"Draft must be approved before sending (current status: {draft.status})")
    lead = db.get(Lead, draft.lead_id)
    if lead is None:
        raise NotFoundError("Lead not found")
    record, created_event = queue_draft_for_send(db, draft, lead)
    if created_event:
        audit.record_audit(db, user_id=user.id, action="draft.send_queued", entity_type="email_draft", entity_id=draft.id, details={"delivery_id": str(record.id), "approved_version": draft.approved_version})
    db.commit()
    enqueue_outbox_dispatch(db)
    db.expire_all()
    draft = _get_draft(db, user, draft_id)
    return serialize_draft(db, draft, details=True)


@router.post("/bulk-approve", response_model=BulkApproveResponse)
def bulk_approve(payload: BulkApproveRequest, user: CurrentUser, db: DbSession) -> BulkApproveResponse:
    if not payload.all_pending and not payload.draft_ids:
        raise ValidationError("Provide draft_ids or set all_pending=true")
    stmt = select(EmailDraft).where(EmailDraft.user_id == user.id)
    if payload.all_pending:
        if payload.campaign_id:
            stmt = stmt.where(EmailDraft.campaign_id == payload.campaign_id)
        stmt = stmt.where(EmailDraft.status == "pending_approval")
    else:
        ids = [uuid.UUID(str(i)) for i in payload.draft_ids or []]
        if len(ids) > 500:
            raise ValidationError("At most 500 drafts can be approved in one request")
        stmt = stmt.where(EmailDraft.id.in_(ids))
    drafts = db.scalars(stmt.order_by(EmailDraft.created_at.asc())).all()
    approved = 0
    skipped = 0
    for draft in drafts:
        if _apply_approval(db, user, draft):
            approved += 1
        else:
            skipped += 1
    if payload.draft_ids and not payload.all_pending:
        skipped += max(0, len(set(payload.draft_ids)) - len(drafts))
    if approved:
        db.commit()
        audit.record_audit(db, user_id=user.id, action="draft.bulk_approved", entity_type="email_draft", entity_id=None, details={"approved": approved, "skipped": skipped})
        db.commit()
    resumed = _resume_waiting(db, user.id)
    _run_resumed(resumed)
    db.expire_all()
    pending_remaining = db.scalar(select(func.count(EmailDraft.id)).where(EmailDraft.user_id == user.id, EmailDraft.status == "pending_approval")) or 0
    return BulkApproveResponse(approved=approved, skipped=skipped, pending_remaining=pending_remaining)
