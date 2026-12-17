"""Deterministic lead scoring engine."""
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, Lead, LeadScore, ScoringProfile, User

DEFAULT_WEIGHTS: dict[str, float] = {
    "job_title": 30,
    "company_fit": 20,
    "industry_fit": 20,
    "data_completeness": 15,
    "contactability": 15,
}

DEFAULT_CRITERIA: dict[str, Any] = {
    "target_industries": [
        "SaaS", "Fintech", "E-commerce", "Healthcare",
        "Cybersecurity", "Artificial Intelligence", "Software",
    ],
    "target_employee_min": 51,
    "target_employee_max": 500,
    "high_threshold": 75,
    "medium_threshold": 55,
}

SENIORITY_KEYWORDS: list[tuple[str, float]] = [
    ("founder", 1.0), ("owner", 1.0), ("chief", 1.0), ("ceo", 1.0), ("cto", 1.0),
    ("cmo", 1.0), ("coo", 1.0), ("cfo", 1.0), ("cro", 1.0), ("president", 0.9),
    ("partner", 0.9), ("vice president", 0.8), ("vp", 0.8), ("head", 0.75),
    ("director", 0.65), ("manager", 0.45), ("principal", 0.25), ("lead", 0.25),
    ("senior", 0.2), ("specialist", 0.15), ("engineer", 0.1),
]

SIZE_BAND_MIDPOINTS: dict[str, int] = {
    "1-10": 5, "11-50": 30, "51-200": 125, "201-500": 350,
    "501-1000": 750, "1001-5000": 3000, "5001+": 8000, "5000+": 8000,
}


def estimate_employee_count(company: Company) -> int | None:
    if company.employee_count is not None:
        return company.employee_count
    band = (company.company_size or "").strip().lower().replace(" ", "").replace("employees", "")
    return SIZE_BAND_MIDPOINTS.get(band)


def _title_score(job_title: str | None) -> tuple[float, str]:
    title = (job_title or "").lower()
    if not title:
        return 0.1, "No job title on record"
    for keyword, value in SENIORITY_KEYWORDS:
        if keyword in title:
            return value, f"Title matches seniority keyword '{keyword}'"
    return 0.1, "Job title has no recognized seniority keyword"


def _company_fit(company: Company, criteria: dict[str, Any]) -> tuple[float, str]:
    lo = int(criteria.get("target_employee_min", 20))
    hi = int(criteria.get("target_employee_max", 1000))
    count = estimate_employee_count(company)
    if count is None:
        return 0.3, "Company size is unknown"
    if count <= 0:
        return 0.1, "Employee count is zero"
    if lo <= count <= hi:
        return 1.0, f"{count} employees is inside the target range {lo}-{hi}"
    if count < lo:
        return max(0.2, round(count / lo, 3)), f"{count} employees is below the target range {lo}-{hi}"
    return max(0.2, round(hi / count, 3)), f"{count} employees is above the target range {lo}-{hi}"


def _industry_fit(company: Company, criteria: dict[str, Any]) -> tuple[float, str]:
    targets = [str(t).lower() for t in criteria.get("target_industries", DEFAULT_CRITERIA["target_industries"])]
    industry = (company.industry or "").strip()
    if not industry:
        return 0.2, "Industry is unknown"
    lowered = industry.lower()
    if any(t in lowered or lowered in t for t in targets):
        return 1.0, f"Industry '{industry}' is a target industry"
    return 0.3, f"Industry '{industry}' is outside the target list"


def _data_completeness(lead: Lead, company: Company) -> tuple[float, str]:
    fields = {
        "website": bool(company.website or company.domain),
        "industry": bool(company.industry),
        "country": bool(company.country),
        "description": bool(company.description),
        "employee_count": estimate_employee_count(company) is not None,
        "contact_email": bool(lead.contact_email),
        "job_title": bool(lead.job_title),
        "linkedin_url": bool(lead.linkedin_url),
    }
    present = sum(1 for value in fields.values() if value)
    return round(present / len(fields), 3), f"{present} of {len(fields)} data fields are present"


def _contactability(lead: Lead) -> tuple[float, str]:
    score = 0.0
    reasons: list[str] = []
    if lead.contact_email:
        score += 0.65
        reasons.append("email")
    if lead.linkedin_url:
        score += 0.25
        reasons.append("LinkedIn")
    if lead.job_title:
        score += 0.1
        reasons.append("job title")
    if not reasons:
        return 0.0, "No contact channel on record"
    return round(min(score, 1.0), 3), "Contact channels: " + ", ".join(reasons)


def compute_score(lead: Lead, company: Company, weights: dict[str, float], criteria: dict[str, Any]) -> tuple[int, str, dict[str, Any]]:
    criteria = {**DEFAULT_CRITERIA, **(criteria or {})}
    weights = {**DEFAULT_WEIGHTS, **(weights or {})}
    parts: dict[str, tuple[float, str]] = {
        "job_title": _title_score(lead.job_title),
        "company_fit": _company_fit(company, criteria),
        "industry_fit": _industry_fit(company, criteria),
        "data_completeness": _data_completeness(lead, company),
        "contactability": _contactability(lead),
    }
    breakdown: dict[str, Any] = {}
    total = 0.0
    for key, (ratio, reason) in parts.items():
        weight = float(weights.get(key, 0))
        points = round(weight * ratio, 2)
        total += points
        breakdown[key] = {"ratio": round(ratio, 3), "weight": weight, "points": points, "reason": reason, "label": key.replace("_", " ").title()}
    score = int(round(min(max(total, 0), 100)))
    high = float(criteria.get("high_threshold", 70))
    medium = float(criteria.get("medium_threshold", 45))
    priority = "high" if score >= high else ("medium" if score >= medium else "low")
    breakdown["total"] = score
    breakdown["priority"] = priority
    return score, priority, breakdown


def get_or_create_default_profile(db: Session, user_id: uuid.UUID) -> ScoringProfile:
    profile = db.scalar(
        select(ScoringProfile).where(ScoringProfile.user_id == user_id, ScoringProfile.is_default.is_(True)).order_by(ScoringProfile.created_at.asc())
    )
    if profile:
        return profile
    profile = ScoringProfile(
        user_id=user_id,
        name="Default ICP Fit",
        description="Balanced fit model: seniority, company size, target industry, data completeness and reachability.",
        weights=dict(DEFAULT_WEIGHTS),
        criteria=dict(DEFAULT_CRITERIA),
        version=1,
        is_default=True,
    )
    db.add(profile)
    db.flush()
    return profile


def score_lead(db: Session, user_id: uuid.UUID, lead: Lead, profile: ScoringProfile, *, reuse_existing: bool = False) -> LeadScore:
    if reuse_existing:
        existing = db.scalar(
            select(LeadScore).where(
                LeadScore.lead_id == lead.id,
                LeadScore.user_id == user_id,
                LeadScore.scoring_profile_id == profile.id,
                LeadScore.profile_version == profile.version,
            ).order_by(LeadScore.created_at.desc())
        )
        if existing:
            return existing
    company = db.get(Company, lead.company_id)
    assert company is not None
    score, priority, breakdown = compute_score(lead, company, profile.weights or {}, profile.criteria or {})
    row = LeadScore(
        user_id=user_id,
        lead_id=lead.id,
        scoring_profile_id=profile.id,
        profile_name=profile.name,
        profile_version=profile.version,
        score=score,
        priority=priority,
        breakdown=breakdown,
    )
    db.add(row)
    db.flush()
    return row


def rescore_leads(db: Session, user_id: uuid.UUID, profile: ScoringProfile) -> int:
    leads = db.scalars(select(Lead).where(Lead.user_id == user_id)).all()
    for lead in leads:
        score_lead(db, user_id, lead, profile, reuse_existing=False)
    db.flush()
    return len(leads)
