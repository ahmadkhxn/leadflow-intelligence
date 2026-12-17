"""Aggregated analytics for the dashboard."""
import uuid

from fastapi import APIRouter
from sqlalchemy import func, select

from app.core.deps import CurrentUser, DbSession
from app.models import (
    Company,
    EmailDeliveryRecord,
    EmailDraft,
    EnrichmentRecord,
    Lead,
    LeadScore,
    User,
    WorkflowExecution,
)
from app.schemas import AnalyticsSummary, LabelCount

router = APIRouter(prefix="/analytics", tags=["analytics"])


def _group_counts(db, column, user_column, user_id: uuid.UUID, model) -> dict[str, int]:
    rows = db.execute(select(column, func.count()).where(user_column == user_id).group_by(column)).all()
    return {(label or "Unknown"): int(count) for label, count in rows}


@router.get("/summary", response_model=AnalyticsSummary)
def summary(user: CurrentUser, db: DbSession) -> AnalyticsSummary:
    uid = user.id
    total_leads = db.scalar(select(func.count(Lead.id)).where(Lead.user_id == uid)) or 0
    total_companies = db.scalar(select(func.count(Company.id)).where(Company.user_id == uid)) or 0
    enriched_companies = db.scalar(
        select(func.count(func.distinct(EnrichmentRecord.company_id))).where(EnrichmentRecord.user_id == uid, EnrichmentRecord.status == "success")
    ) or 0

    latest_scores: dict[uuid.UUID, LeadScore] = {}
    for score in db.scalars(select(LeadScore).where(LeadScore.user_id == uid).order_by(LeadScore.created_at.desc())).all():
        latest_scores.setdefault(score.lead_id, score)

    scored_values = [s.score for s in latest_scores.values()]
    average_score = round(sum(scored_values) / len(scored_values), 1) if scored_values else None
    priority_counts = {"high": 0, "medium": 0, "low": 0}
    histogram = {"0-19": 0, "20-39": 0, "40-59": 0, "60-79": 0, "80-100": 0}
    for s in latest_scores.values():
        priority_counts[s.priority] = priority_counts.get(s.priority, 0) + 1
        if s.score < 20:
            histogram["0-19"] += 1
        elif s.score < 40:
            histogram["20-39"] += 1
        elif s.score < 60:
            histogram["40-59"] += 1
        elif s.score < 80:
            histogram["60-79"] += 1
        else:
            histogram["80-100"] += 1

    draft_counts = _group_counts(db, EmailDraft.status, EmailDraft.user_id, uid, EmailDraft)
    delivery_counts = _group_counts(db, EmailDeliveryRecord.status, EmailDeliveryRecord.user_id, uid, EmailDeliveryRecord)
    workflow_counts = _group_counts(db, WorkflowExecution.status, WorkflowExecution.user_id, uid, WorkflowExecution)

    industry_rows = db.execute(
        select(Company.industry, func.count(Lead.id))
        .join(Lead, Lead.company_id == Company.id)
        .where(Lead.user_id == uid, Company.user_id == uid)
        .group_by(Company.industry)
        .order_by(func.count(Lead.id).desc())
        .limit(8)
    ).all()
    country_rows = db.execute(
        select(Company.country, func.count(Lead.id))
        .join(Lead, Lead.company_id == Company.id)
        .where(Lead.user_id == uid, Company.user_id == uid)
        .group_by(Company.country)
        .order_by(func.count(Lead.id).desc())
        .limit(8)
    ).all()

    enriched_leads = db.scalar(
        select(func.count(func.distinct(Lead.id)))
        .join(Company, Lead.company_id == Company.id)
        .where(
            Lead.user_id == uid,
            select(EnrichmentRecord.id)
            .where(EnrichmentRecord.company_id == Company.id, EnrichmentRecord.status == "success")
            .exists(),
        )
    ) or 0
    drafted_leads = db.scalar(select(func.count(func.distinct(EmailDraft.lead_id))).where(EmailDraft.user_id == uid)) or 0
    approved_drafts = db.scalar(
        select(func.count(EmailDraft.id)).where(EmailDraft.user_id == uid, EmailDraft.approved_version.is_not(None))
    ) or 0
    sent_drafts = db.scalar(select(func.count(EmailDraft.id)).where(EmailDraft.user_id == uid, EmailDraft.status == "sent")) or 0

    return AnalyticsSummary(
        total_leads=total_leads,
        total_companies=total_companies,
        enriched_companies=enriched_companies,
        unscored_leads=max(0, total_leads - len(latest_scores)),
        average_score=average_score,
        priority_distribution=[LabelCount(label=k, count=v) for k, v in priority_counts.items()],
        draft_status_counts=[LabelCount(label=k, count=v) for k, v in sorted(draft_counts.items())],
        delivery_status_counts=[LabelCount(label=k, count=v) for k, v in sorted(delivery_counts.items())],
        workflow_status_counts=[LabelCount(label=k, count=v) for k, v in sorted(workflow_counts.items())],
        industry_distribution=[LabelCount(label=str(label or "Unknown"), count=int(count)) for label, count in industry_rows],
        country_distribution=[LabelCount(label=str(label or "Unknown"), count=int(count)) for label, count in country_rows],
        score_histogram=[LabelCount(label=k, count=v) for k, v in histogram.items()],
        funnel={
            "leads": total_leads,
            "enriched": enriched_leads,
            "scored": len(latest_scores),
            "drafted": drafted_leads,
            "approved": approved_drafts,
            "sent": sent_drafts,
        },
    )
