"""Company enrichment providers and orchestration.

Providers share one interface: ``enrich(company) -> dict`` with normalized keys
(industry, employee_count, company_size, country, description, website, domain).
Transient failures raise TransientProviderError; permanent failures raise
PermanentProviderError. The mock provider is deterministic and is the default.
"""
import hashlib
import time
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import PermanentProviderError, TransientProviderError
from app.core.logging import get_logger, workflow_id_var
from app.core.redis_client import get_redis
from app.models import Company, EnrichmentRecord

logger = get_logger(__name__)

INDUSTRIES = [
    "SaaS", "Fintech", "E-commerce", "Healthcare", "Logistics",
    "Cybersecurity", "Artificial Intelligence", "Manufacturing",
]
COUNTRIES = ["United States", "United Kingdom", "Germany", "Canada", "India", "Australia", "Singapore", "Netherlands"]
SIZE_BANDS = [(1, 10, "1-10"), (11, 50, "11-50"), (51, 200, "51-200"), (201, 500, "201-500"), (501, 1000, "501-1000"), (1001, 5000, "1001-5000"), (5001, 100000, "5001+")]


def size_band(employee_count: int) -> str:
    for lo, hi, label in SIZE_BANDS:
        if lo <= employee_count <= hi:
            return label
    return "5001+"


class EnrichmentProvider:
    name = "base"
    provider_type = "mock"

    def enrich(self, company: Company) -> dict[str, Any]:
        raise NotImplementedError


class MockEnrichmentProvider(EnrichmentProvider):
    """Deterministic synthetic provider. Same company -> same result."""

    name = "mock"
    provider_type = "mock"

    def enrich(self, company: Company) -> dict[str, Any]:
        settings = get_settings()
        if settings.enrichment_simulate_failure:
            # Simulate an external API timeout for the first N provider calls of a workflow run.
            # One counter per workflow means a retried step recovers instead of failing on the next company.
            workflow_id = workflow_id_var.get()
            key = f"enrich:sim:workflow:{workflow_id}" if workflow_id else f"enrich:sim:manual:{company.id}"
            try:
                attempts = get_redis().incr(key)
                get_redis().expire(key, 3600)
            except Exception:
                attempts = 1
            if attempts <= settings.enrichment_fail_first_attempts:
                raise TransientProviderError(
                    f"Simulated enrichment timeout (failure {attempts} of {settings.enrichment_fail_first_attempts} allowed for this run)"
                )
        digest = hashlib.sha256((company.domain or company.name).encode("utf-8")).digest()
        # Keep facts that came from the CSV; only infer what is missing.
        industry = company.industry or INDUSTRIES[digest[0] % len(INDUSTRIES)]
        country = company.country or COUNTRIES[digest[1] % len(COUNTRIES)]
        employee_count = 15 + (int.from_bytes(digest[2:4], "big") % 980)
        band = size_band(employee_count)
        focus = {
            "SaaS": "cloud software for operations teams",
            "Fintech": "payments and financial infrastructure",
            "E-commerce": "online retail and marketplace tools",
            "Healthcare": "digital health and care coordination",
            "Logistics": "supply chain visibility and freight software",
            "Cybersecurity": "security monitoring and risk tooling",
            "Artificial Intelligence": "applied machine learning products",
            "Manufacturing": "industrial automation and connected factories",
        }.get(industry, "business software")
        description = f"{company.name} is a {industry} company focused on {focus}. It has about {employee_count} employees and is based in {country}."
        return {
            "industry": industry,
            "country": country,
            "employee_count": employee_count,
            "company_size": band,
            "description": description,
        }


class GenericHttpEnrichmentProvider(EnrichmentProvider):
    """Real HTTP adapter. Expects a JSON API that accepts {domain, name} and returns the fields."""

    name = "generic"
    provider_type = "real"

    def enrich(self, company: Company) -> dict[str, Any]:
        settings = get_settings()
        if not settings.enrichment_api_url:
            raise PermanentProviderError("ENRICHMENT_API_URL is not configured")
        headers = {"Content-Type": "application/json"}
        if settings.enrichment_api_key:
            headers["Authorization"] = f"Bearer {settings.enrichment_api_key}"
        try:
            response = httpx.post(
                settings.enrichment_api_url,
                json={"domain": company.domain, "name": company.name, "website": company.website},
                headers=headers,
                timeout=settings.enrichment_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise TransientProviderError(f"Enrichment request timed out after {settings.enrichment_timeout_seconds}s") from exc
        except httpx.HTTPError as exc:
            raise TransientProviderError(f"Enrichment request failed: {exc}") from exc
        if response.status_code in (401, 403, 404, 422):
            raise PermanentProviderError(f"Enrichment provider rejected the request (HTTP {response.status_code})")
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientProviderError(f"Enrichment provider returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise TransientProviderError("Enrichment provider returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise TransientProviderError("Enrichment provider returned an unexpected payload")
        result: dict[str, Any] = {}
        for key in ("industry", "country", "company_size", "description", "website", "domain"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                result[key] = value.strip()[:2000]
        if payload.get("employee_count") is not None:
            try:
                result["employee_count"] = max(0, int(payload["employee_count"]))
            except (TypeError, ValueError):
                pass
        return result


def get_provider() -> EnrichmentProvider:
    settings = get_settings()
    if settings.enrichment_provider == "generic":
        return GenericHttpEnrichmentProvider()
    return MockEnrichmentProvider()


def apply_enrichment(company: Company, data: dict[str, Any]) -> list[str]:
    """Fill only missing company fields. Imported data is never overwritten by enrichment."""
    updated: list[str] = []
    for key in ("industry", "country", "company_size", "description", "website", "domain"):
        value = data.get(key)
        if value and not getattr(company, key):
            setattr(company, key, value)
            updated.append(key)
    if data.get("employee_count") is not None and company.employee_count is None:
        company.employee_count = data["employee_count"]
        updated.append("employee_count")
        if not company.company_size:
            company.company_size = size_band(company.employee_count)
            updated.append("company_size")
    return updated


def enrich_company(db: Session, company: Company, *, force: bool = False) -> EnrichmentRecord:
    """Call the provider for one company and store an EnrichmentRecord.

    Raises TransientProviderError / PermanentProviderError after storing a failed record.
    """
    provider = get_provider()
    started = time.perf_counter()
    now = time.time()
    record = EnrichmentRecord(
        user_id=company.user_id,
        company_id=company.id,
        provider=provider.name,
        provider_type=provider.provider_type,
        status="failed",
    )
    try:
        data = provider.enrich(company)
    except (TransientProviderError, PermanentProviderError) as exc:
        record.error = str(exc)
        record.duration_ms = int((time.perf_counter() - started) * 1000)
        db.add(record)
        db.flush()
        raise
    fields_updated = apply_enrichment(company, data)
    record.status = "success"
    record.data = data
    record.fields_updated = fields_updated
    record.duration_ms = int((time.perf_counter() - started) * 1000)
    from datetime import datetime, timezone

    record.completed_at = datetime.fromtimestamp(now, tz=timezone.utc)
    db.add(record)
    db.flush()
    return record


def has_successful_enrichment(db: Session, company_id) -> bool:
    return db.scalar(
        select(EnrichmentRecord.id).where(EnrichmentRecord.company_id == company_id, EnrichmentRecord.status == "success").limit(1)
    ) is not None
