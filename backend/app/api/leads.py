"""Leads and companies endpoints. All queries are scoped to the current user."""
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser, DbSession
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models import Company, EmailDraft, EnrichmentRecord, Lead, LeadScore, User
from app.schemas import (
    CompanyOut,
    CompanyUpdate,
    EnrichmentRecordOut,
    LeadDetail,
    LeadOut,
    LeadUpdate,
    Page,
    ScoreOut,
)
from app.services.audit import record_audit
from app.services.normalization import (
    clean_email,
    clean_text,
    company_dedupe_key,
    extract_domain,
    is_valid_email,
    lead_dedupe_key,
    normalize_company_name,
    normalize_website,
)

router = APIRouter(tags=["leads"])


def _get_lead(db: Session, user: User, lead_id: uuid.UUID) -> Lead:
    lead = db.scalar(select(Lead).where(Lead.id == lead_id, Lead.user_id == user.id))
    if lead is None:
        raise NotFoundError("Lead not found")
    return lead


def _score_out(score: LeadScore) -> ScoreOut:
    return ScoreOut.model_validate(score)


def _lead_out(lead: Lead, company: Company, score: LeadScore | None, draft_status: str | None) -> LeadOut:
    return LeadOut(
        id=lead.id,
        company_id=lead.company_id,
        contact_name=lead.contact_name,
        contact_email=lead.contact_email,
        job_title=lead.job_title,
        linkedin_url=lead.linkedin_url,
        source=lead.source,
        needs_review=lead.needs_review,
        created_at=lead.created_at,
        updated_at=lead.updated_at,
        company=CompanyOut.model_validate(company),
        latest_score=_score_out(score) if score else None,
        latest_draft_status=draft_status,
    )


def _latest_maps(db: Session, user_id: uuid.UUID) -> tuple[dict[uuid.UUID, LeadScore], dict[uuid.UUID, EmailDraft]]:
    latest_scores: dict[uuid.UUID, LeadScore] = {}
    for score in db.scalars(select(LeadScore).where(LeadScore.user_id == user_id).order_by(LeadScore.created_at.desc())).all():
        latest_scores.setdefault(score.lead_id, score)
    latest_drafts: dict[uuid.UUID, EmailDraft] = {}
    for draft in db.scalars(select(EmailDraft).where(EmailDraft.user_id == user_id).order_by(EmailDraft.created_at.desc())).all():
        latest_drafts.setdefault(draft.lead_id, draft)
    return latest_scores, latest_drafts


@router.get("/leads", response_model=Page[LeadOut])
def list_leads(
    user: CurrentUser,
    db: DbSession,
    search: str | None = Query(default=None, max_length=200),
    priority: Literal["high", "medium", "low"] | None = None,
    industry: str | None = Query(default=None, max_length=150),
    country: str | None = Query(default=None, max_length=150),
    needs_review: bool | None = None,
    sort: Literal["score", "created_at", "company", "contact"] = "score",
    order: Literal["asc", "desc"] = "desc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
) -> Page[LeadOut]:
    rows = db.execute(
        select(Lead, Company).join(Company, Lead.company_id == Company.id).where(Lead.user_id == user.id)
    ).all()
    latest_scores, latest_drafts = _latest_maps(db, user.id)

    items: list[tuple[Lead, Company, LeadScore | None, EmailDraft | None]] = []
    term = clean_text(search).lower() if search else ""
    for lead, company in rows:
        score = latest_scores.get(lead.id)
        if priority and (score is None or score.priority != priority):
            continue
        if industry and (company.industry or "").lower() != industry.lower():
            continue
        if country and (company.country or "").lower() != country.lower():
            continue
        if needs_review is not None and bool(lead.needs_review or company.needs_review) != needs_review:
            continue
        if term:
            haystack = " ".join(filter(None, [lead.contact_name, lead.contact_email, lead.job_title, company.name, company.domain])).lower()
            if term not in haystack:
                continue
        items.append((lead, company, score, latest_drafts.get(lead.id)))

    def sort_key(item: tuple[Lead, Company, LeadScore | None, EmailDraft | None]) -> Any:
        lead, company, score, _ = item
        if sort == "score":
            return (score.score if score else -1, lead.created_at)
        if sort == "company":
            return (company.name.lower(), lead.contact_name.lower())
        if sort == "contact":
            return (lead.contact_name.lower(), company.name.lower())
        return lead.created_at

    items.sort(key=sort_key, reverse=(order == "desc"))
    total = len(items)
    start = (page - 1) * page_size
    page_items = items[start:start + page_size]
    return Page[LeadOut](
        items=[_lead_out(lead, company, score, draft.status if draft else None) for lead, company, score, draft in page_items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/leads/{lead_id}", response_model=LeadDetail)
def get_lead(lead_id: uuid.UUID, user: CurrentUser, db: DbSession) -> LeadDetail:
    lead = _get_lead(db, user, lead_id)
    company = db.get(Company, lead.company_id)
    assert company is not None
    scores = db.scalars(select(LeadScore).where(LeadScore.lead_id == lead.id, LeadScore.user_id == user.id).order_by(LeadScore.created_at.desc())).all()
    drafts = db.scalars(select(EmailDraft).where(EmailDraft.lead_id == lead.id, EmailDraft.user_id == user.id).order_by(EmailDraft.created_at.desc())).all()
    enrichment = db.scalars(select(EnrichmentRecord).where(EnrichmentRecord.company_id == company.id, EnrichmentRecord.user_id == user.id).order_by(EnrichmentRecord.created_at.desc()).limit(10)).all()
    latest_score = scores[0] if scores else None
    base = _lead_out(lead, company, latest_score, drafts[0].status if drafts else None)
    return LeadDetail(
        **base.model_dump(),
        original_data=lead.original_data,
        score_history=[_score_out(s) for s in scores],
        drafts=[{"id": str(d.id), "subject": d.subject, "status": d.status, "version": d.version, "campaign_id": str(d.campaign_id), "created_at": d.created_at.isoformat()} for d in drafts],
        enrichment=[EnrichmentRecordOut.model_validate(e).model_dump(mode="json") for e in enrichment],
    )


@router.patch("/leads/{lead_id}", response_model=LeadOut)
def update_lead(lead_id: uuid.UUID, payload: LeadUpdate, user: CurrentUser, db: DbSession) -> LeadOut:
    lead = _get_lead(db, user, lead_id)
    company = db.get(Company, lead.company_id)
    assert company is not None
    updates = payload.model_dump(exclude_unset=True)
    if "contact_email" in updates and updates["contact_email"] is not None:
        email = clean_email(updates["contact_email"])
        if email and not is_valid_email(email):
            raise ValidationError("contact_email is not a valid email address")
        updates["contact_email"] = email
        lead.original_contact_email = email
    for key, value in updates.items():
        if key in ("contact_name", "job_title", "linkedin_url") and value is not None:
            value = clean_text(value)
        setattr(lead, key, value)
    new_key = lead_dedupe_key(lead.contact_name, lead.contact_email, company.name)
    if new_key != lead.dedupe_key:
        clash = db.scalar(select(Lead.id).where(Lead.user_id == user.id, Lead.dedupe_key == new_key, Lead.id != lead.id))
        if clash is not None:
            raise ConflictError("Another lead already has this email or name and company")
        lead.dedupe_key = new_key
    record_audit(db, user_id=user.id, action="lead.updated", entity_type="lead", entity_id=lead.id, details={"fields": sorted(updates.keys())})
    db.commit()
    db.refresh(lead)
    scores = db.scalars(select(LeadScore).where(LeadScore.lead_id == lead.id).order_by(LeadScore.created_at.desc())).all()
    drafts = db.scalars(select(EmailDraft).where(EmailDraft.lead_id == lead.id).order_by(EmailDraft.created_at.desc())).all()
    return _lead_out(lead, company, scores[0] if scores else None, drafts[0].status if drafts else None)


@router.delete("/leads/{lead_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_lead(lead_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    lead = _get_lead(db, user, lead_id)
    record_audit(db, user_id=user.id, action="lead.deleted", entity_type="lead", entity_id=lead.id)
    db.delete(lead)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Companies
# ---------------------------------------------------------------------------

def _get_company(db: Session, user: User, company_id: uuid.UUID) -> Company:
    company = db.scalar(select(Company).where(Company.id == company_id, Company.user_id == user.id))
    if company is None:
        raise NotFoundError("Company not found")
    return company


@router.get("/companies", response_model=Page[CompanyOut])
def list_companies(
    user: CurrentUser,
    db: DbSession,
    search: str | None = Query(default=None, max_length=200),
    needs_review: bool | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
) -> Page[CompanyOut]:
    stmt = select(Company).where(Company.user_id == user.id)
    if search:
        term = f"%{clean_text(search).lower()}%"
        stmt = stmt.where(or_(func.lower(Company.name).like(term), func.lower(func.coalesce(Company.domain, "")).like(term)))
    if needs_review is not None:
        stmt = stmt.where(Company.needs_review.is_(needs_review))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Company.name.asc()).offset((page - 1) * page_size).limit(page_size)).all()
    return Page[CompanyOut](items=[CompanyOut.model_validate(c) for c in rows], total=total, page=page, page_size=page_size)


@router.get("/companies/{company_id}")
def get_company(company_id: uuid.UUID, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    company = _get_company(db, user, company_id)
    records = db.scalars(select(EnrichmentRecord).where(EnrichmentRecord.company_id == company.id, EnrichmentRecord.user_id == user.id).order_by(EnrichmentRecord.created_at.desc()).limit(20)).all()
    count = db.scalar(select(func.count(Lead.id)).where(Lead.company_id == company.id, Lead.user_id == user.id)) or 0
    return {
        "company": CompanyOut.model_validate(company).model_dump(mode="json"),
        "lead_count": count,
        "enrichment": [EnrichmentRecordOut.model_validate(r).model_dump(mode="json") for r in records],
    }


@router.patch("/companies/{company_id}", response_model=CompanyOut)
def update_company(company_id: uuid.UUID, payload: CompanyUpdate, user: CurrentUser, db: DbSession) -> CompanyOut:
    company = _get_company(db, user, company_id)
    updates = payload.model_dump(exclude_unset=True)
    for key, value in updates.items():
        if isinstance(value, str):
            value = clean_text(value) or None
        setattr(company, key, value)
    if "name" in updates or "website" in updates or "country" in updates:
        if company.name:
            company.normalized_name = normalize_company_name(company.name)
        if "website" in updates:
            company.domain = extract_domain(company.website) if company.website else None
            company.website = normalize_website(company.website, company.domain) if company.website else None
        new_key = company_dedupe_key(company.name, company.domain, company.country)
        if new_key != company.dedupe_key:
            clash = db.scalar(select(Company.id).where(Company.user_id == user.id, Company.dedupe_key == new_key, Company.id != company.id))
            if clash is not None:
                raise ConflictError("Another company already has this domain or name and country")
            company.dedupe_key = new_key
    if payload.needs_review is False:
        company.needs_review = False
    record_audit(db, user_id=user.id, action="company.updated", entity_type="company", entity_id=company.id, details={"fields": sorted(updates.keys())})
    db.commit()
    db.refresh(company)
    return CompanyOut.model_validate(company)
