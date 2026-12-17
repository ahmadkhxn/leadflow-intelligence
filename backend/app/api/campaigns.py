"""Campaign management."""
import uuid

from fastapi import APIRouter, Query, Response, status
from sqlalchemy import func, select

from app.core.deps import CurrentUser, DbSession
from app.core.errors import ConflictError, NotFoundError
from app.models import Campaign, EmailDraft, ScoringProfile
from app.schemas import CampaignCreate, CampaignOut, CampaignUpdate, Page
from app.services.audit import record_audit

router = APIRouter(prefix="/campaigns", tags=["campaigns"])


def _get_campaign(db, user, campaign_id: uuid.UUID) -> Campaign:
    campaign = db.scalar(select(Campaign).where(Campaign.id == campaign_id, Campaign.user_id == user.id))
    if campaign is None:
        raise NotFoundError("Campaign not found")
    return campaign


@router.get("", response_model=Page[CampaignOut])
def list_campaigns(
    user: CurrentUser,
    db: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> Page[CampaignOut]:
    total = db.scalar(select(func.count(Campaign.id)).where(Campaign.user_id == user.id)) or 0
    rows = db.scalars(
        select(Campaign).where(Campaign.user_id == user.id).order_by(Campaign.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return Page[CampaignOut](items=[CampaignOut.model_validate(c) for c in rows], total=total, page=page, page_size=page_size)


@router.post("", response_model=CampaignOut, status_code=status.HTTP_201_CREATED)
def create_campaign(payload: CampaignCreate, user: CurrentUser, db: DbSession) -> CampaignOut:
    if payload.scoring_profile_id is not None:
        profile = db.scalar(select(ScoringProfile.id).where(ScoringProfile.id == payload.scoring_profile_id, ScoringProfile.user_id == user.id))
        if profile is None:
            raise NotFoundError("Scoring profile not found")
    campaign = Campaign(
        user_id=user.id,
        name=payload.name.strip(),
        objective=payload.objective.strip(),
        tone=payload.tone,
        email_length=payload.email_length,
        scoring_profile_id=payload.scoring_profile_id,
        sender_name=payload.sender_name.strip(),
        sender_title=payload.sender_title.strip(),
        status="active",
    )
    db.add(campaign)
    db.flush()
    record_audit(db, user_id=user.id, action="campaign.created", entity_type="campaign", entity_id=campaign.id, details={"name": campaign.name})
    db.commit()
    db.refresh(campaign)
    return CampaignOut.model_validate(campaign)


@router.get("/{campaign_id}", response_model=CampaignOut)
def get_campaign(campaign_id: uuid.UUID, user: CurrentUser, db: DbSession) -> CampaignOut:
    return CampaignOut.model_validate(_get_campaign(db, user, campaign_id))


@router.patch("/{campaign_id}", response_model=CampaignOut)
def update_campaign(campaign_id: uuid.UUID, payload: CampaignUpdate, user: CurrentUser, db: DbSession) -> CampaignOut:
    campaign = _get_campaign(db, user, campaign_id)
    updates = payload.model_dump(exclude_unset=True)
    for key, value in updates.items():
        if value is not None:
            setattr(campaign, key, value.strip() if isinstance(value, str) else value)
    record_audit(db, user_id=user.id, action="campaign.updated", entity_type="campaign", entity_id=campaign.id, details={"fields": sorted(updates.keys())})
    db.commit()
    db.refresh(campaign)
    return CampaignOut.model_validate(campaign)


@router.delete("/{campaign_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_campaign(campaign_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    campaign = _get_campaign(db, user, campaign_id)
    draft_count = db.scalar(select(func.count(EmailDraft.id)).where(EmailDraft.campaign_id == campaign.id)) or 0
    if draft_count > 0:
        raise ConflictError(f"Campaign has {draft_count} draft(s). Delete or move the drafts first.")
    record_audit(db, user_id=user.id, action="campaign.deleted", entity_type="campaign", entity_id=campaign.id)
    db.delete(campaign)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
