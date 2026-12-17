"""Integration status and connection tests. Secrets are never returned."""
from datetime import datetime, timezone

from fastapi import APIRouter
from sqlalchemy import select

from app.core.config import get_settings
from app.core.deps import CurrentUser, DbSession
from app.core.errors import NotFoundError
from app.models import IntegrationAccount
from app.schemas import IntegrationStatus

router = APIRouter(prefix="/integrations", tags=["integrations"])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _statuses() -> list[dict]:
    s = get_settings()
    enrichment = {
        "category": "enrichment",
        "provider": s.enrichment_provider,
        "mode": "mock" if s.enrichment_provider == "mock" else "real",
        "configured": s.enrichment_provider == "mock" or bool(s.enrichment_api_url),
        "note": (
            "Deterministic synthetic provider. No external calls."
            + (" Failure simulation is ON for the first enrichment attempt of each workflow run." if s.enrichment_simulate_failure else "")
            if s.enrichment_provider == "mock"
            else ("Generic HTTP enrichment endpoint is configured." if s.enrichment_api_url else "Set ENRICHMENT_API_URL and ENRICHMENT_API_KEY to enable the real provider.")
        ),
    }
    llm = {
        "category": "llm",
        "provider": s.llm_provider,
        "mode": "mock" if s.llm_provider == "template" else "real",
        "configured": s.llm_provider == "template" or bool(s.llm_api_key),
        "note": (
            "Deterministic template generator. No external calls."
            if s.llm_provider == "template"
            else ("OpenAI-compatible endpoint is configured." if s.llm_api_key else "Set LLM_API_KEY to enable the LLM provider. Template fallback stays active.")
        ),
    }
    email = {
        "category": "email",
        "provider": s.email_provider,
        "mode": "mock" if s.email_provider == "mock" else "real",
        "configured": s.email_provider == "mock" or bool(s.gmail_access_token and s.email_allow_real_send),
        "note": (
            "Mock delivery provider. No email leaves the system."
            if s.email_provider == "mock"
            else ("Gmail sending is enabled." if s.gmail_access_token and s.email_allow_real_send else "Real sending is blocked. Set GMAIL_ACCESS_TOKEN and EMAIL_ALLOW_REAL_SEND=true to enable Gmail.")
        ),
    }
    return [enrichment, llm, email]


@router.get("", response_model=list[IntegrationStatus])
def list_integrations(user: CurrentUser, db: DbSession) -> list[IntegrationStatus]:
    accounts = {
        (a.category, a.provider): a for a in db.scalars(select(IntegrationAccount).where(IntegrationAccount.user_id == user.id)).all()
    }
    result: list[IntegrationStatus] = []
    for entry in _statuses():
        account = accounts.get((entry["category"], entry["provider"]))
        configured = entry["configured"]
        result.append(IntegrationStatus(
            **entry,
            status=(account.status if account else ("connected" if configured else "not_configured")),
            last_checked_at=account.last_checked_at if account else None,
        ))
    return result


@router.post("/{category}/test", response_model=IntegrationStatus)
def test_integration(category: str, user: CurrentUser, db: DbSession) -> IntegrationStatus:
    entry = next((e for e in _statuses() if e["category"] == category), None)
    if entry is None:
        raise NotFoundError(f"Unknown integration category '{category}'")
    status = "connected" if entry["configured"] else "not_configured"
    if entry["mode"] == "mock":
        note = entry["note"]
    elif status == "connected":
        note = "Configuration is present. Live calls were not made from this test."
    else:
        note = entry["note"]
    account = db.scalar(
        select(IntegrationAccount).where(
            IntegrationAccount.user_id == user.id,
            IntegrationAccount.category == category,
            IntegrationAccount.provider == entry["provider"],
        )
    )
    now = _utcnow()
    if account is None:
        account = IntegrationAccount(user_id=user.id, category=category, provider=entry["provider"], status=status, config={"mode": entry["mode"]}, last_checked_at=now)
        db.add(account)
    else:
        account.status = status
        account.last_checked_at = now
        account.config = {"mode": entry["mode"]}
    db.commit()
    return IntegrationStatus(**{**entry, "note": note}, status=status, last_checked_at=now)
