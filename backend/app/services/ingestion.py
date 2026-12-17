"""CSV ingestion: parse, validate, clean, de-duplicate and persist leads."""
import io
import re
import uuid
from difflib import SequenceMatcher
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.models import Company, ImportJob, Lead
from app.services.normalization import (
    clean_email,
    clean_text,
    company_dedupe_key,
    extract_domain,
    is_valid_email,
    lead_dedupe_key,
    normalize_company_name,
    normalize_person_name,
    normalize_website,
)

MAX_REPORT_EXAMPLES = 20

CANONICAL_COLUMNS = [
    "company_name", "company_website", "industry", "company_size", "country",
    "contact_name", "contact_email", "job_title", "linkedin_url", "source",
]

COLUMN_ALIASES: dict[str, list[str]] = {
    "company_name": ["company_name", "company", "organization", "organisation", "account", "company name", "employer", "account name"],
    "company_website": ["company_website", "website", "company website", "url", "web", "site", "domain", "company domain", "web url"],
    "industry": ["industry", "sector", "vertical"],
    "company_size": ["company_size", "company size", "size", "employees_range", "employee_range", "employees"],
    "country": ["country", "region", "location", "country/region", "country region"],
    "contact_name": ["contact_name", "contact name", "name", "full name", "full_name", "lead name", "contact", "contact person"],
    "contact_email": ["contact_email", "email", "contact email", "work email", "email address", "e-mail", "e mail"],
    "job_title": ["job_title", "title", "role", "position", "job title", "designation"],
    "linkedin_url": ["linkedin_url", "linkedin", "linkedin profile", "linkedin url"],
    "source": ["source", "lead_source", "origin", "channel"],
}

REQUIRED_COLUMNS = ["company_name"]


def _norm_header(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "_", clean_text(value).lower()).strip("_")


ALIAS_LOOKUP: dict[str, str] = {}
for canonical, aliases in COLUMN_ALIASES.items():
    for alias in aliases:
        ALIAS_LOOKUP[_norm_header(alias)] = canonical


def map_columns(headers: list[str]) -> dict[str, str]:
    """Return canonical_column -> original header for recognized headers."""
    mapping: dict[str, str] = {}
    for header in headers:
        canonical = ALIAS_LOOKUP.get(_norm_header(header))
        if canonical and canonical not in mapping:
            mapping[canonical] = header
    return mapping


def read_csv(raw_content: str) -> tuple[pd.DataFrame, dict[str, str]]:
    if not raw_content or not raw_content.strip():
        raise ValidationError("The file is empty")
    try:
        frame = pd.read_csv(
            io.StringIO(raw_content),
            dtype=str,
            keep_default_na=False,
            skip_blank_lines=True,
            on_bad_lines="skip",
            engine="python",
        )
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError(f"Could not parse the file as CSV: {exc}") from exc
    frame.columns = [clean_text(c) for c in frame.columns]
    mapping = map_columns(list(frame.columns))
    missing = [c for c in REQUIRED_COLUMNS if c not in mapping]
    if missing:
        raise ValidationError(
            "Missing required column: company_name. Add a 'company_name' column (or an alias such as 'company' or 'organization').",
            details={"columns_found": list(frame.columns), "missing": missing},
        )
    return frame, mapping


def inspect_csv(raw_content: str) -> dict[str, Any]:
    frame, mapping = read_csv(raw_content)
    return {"columns_found": list(frame.columns), "columns_mapped": mapping, "total_rows": int(len(frame))}


def clean_and_validate(raw_content: str, max_rows: int) -> dict[str, Any]:
    """Validate and clean every row. Invalid rows are reported, never saved."""
    frame, mapping = read_csv(raw_content)
    if len(frame) == 0:
        raise ValidationError("The file has a header row but no data rows")
    if len(frame) > max_rows:
        raise ValidationError(f"The file has {len(frame)} rows. The limit is {max_rows} rows per import.")

    rows: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    for index, record in frame.iterrows():
        row_number = int(index) + 2  # header is row 1
        raw = {c: clean_text(record.get(mapping[c], "")) for c in mapping}
        original = {str(k): clean_text(v) for k, v in record.items() if clean_text(v)}
        reasons: list[str] = []

        company_name = raw.get("company_name", "")
        if not company_name:
            reasons.append("missing company_name")

        email_raw = raw.get("contact_email", "")
        email = clean_email(email_raw) if email_raw else None
        if email and not is_valid_email(email):
            reasons.append(f"invalid contact_email '{email[:80]}'")

        if reasons:
            invalid.append({"row": row_number, "reasons": reasons, "company_name": company_name[:120]})
            continue

        website_raw = raw.get("company_website", "")
        domain = extract_domain(website_raw) if website_raw else None
        country = raw.get("country", "") or None
        website = normalize_website(website_raw, domain)
        lead_key = lead_dedupe_key(raw.get("contact_name", ""), email, company_name)
        comp_key = company_dedupe_key(company_name, domain, country)
        rows.append({
            "row_number": row_number,
            "company_name": company_name[:300],
            "company_key": comp_key,
            "company_website": website,
            "domain": domain,
            "industry": (raw.get("industry") or None),
            "company_size": (raw.get("company_size") or None),
            "country": country,
            "contact_name": raw.get("contact_name", "")[:300],
            "contact_email": email,
            "original_contact_email": email_raw or None,
            "job_title": (raw.get("job_title") or None),
            "linkedin_url": (raw.get("linkedin_url") or None),
            "source": (raw.get("source") or "csv_import")[:100],
            "original_data": original,
            "lead_key": lead_key,
        })

    return {
        "columns_found": list(frame.columns),
        "columns_mapped": mapping,
        "total_rows": int(len(frame)),
        "rows": rows,
        "invalid_rows": len(invalid),
        "invalid_examples": invalid[:MAX_REPORT_EXAMPLES],
    }


def _fuzzy_match(company_name: str, comp_key: str, existing: list[tuple[uuid.UUID, str, str, str]]) -> dict[str, Any] | None:
    """Find a likely existing company with a different dedupe key. Only flags for review."""
    norm = normalize_company_name(company_name)
    if not norm:
        return None
    best: tuple[float, uuid.UUID, str] | None = None
    for existing_id, existing_name, existing_norm, existing_key in existing:
        if existing_key == comp_key:
            continue
        if existing_norm == norm:
            ratio = 1.0
        elif existing_norm[:3] == norm[:3] and abs(len(existing_norm) - len(norm)) <= 8:
            ratio = SequenceMatcher(None, norm, existing_norm).ratio()
        else:
            continue
        if ratio >= 0.9 and (best is None or ratio > best[0]):
            best = (ratio, existing_id, existing_name)
    if best is None:
        return None
    return {"matched_company_id": str(best[1]), "matched_company_name": best[2], "similarity": round(best[0], 3)}


def detect_duplicates(db: Session, user_id: uuid.UUID, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Remove duplicates inside the file and flag likely matches with existing companies."""
    existing_companies = [
        (row.id, row.name, normalize_company_name(row.name), row.dedupe_key)
        for row in db.scalars(select(Company).where(Company.user_id == user_id)).all()
    ]
    seen_leads: dict[str, int] = {}
    unique_rows: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    review_map: dict[str, dict[str, Any]] = {}

    for row in rows:
        key = row["lead_key"]
        if key in seen_leads:
            duplicates.append({
                "row": row["row_number"],
                "reason": "duplicate inside the file",
                "duplicate_of_row": seen_leads[key],
                "company_name": row["company_name"],
            })
            continue
        seen_leads[key] = row["row_number"]
        unique_rows.append(row)
        match = _fuzzy_match(row["company_name"], row["company_key"], existing_companies)
        if match:
            review_map[key] = {"row": row["row_number"], "company_name": row["company_name"], **match}

    return {
        "rows": unique_rows,
        "duplicate_rows": len(duplicates),
        "duplicate_examples": duplicates[:MAX_REPORT_EXAMPLES],
        "review_map": review_map,
        "review_flags": len(review_map),
    }


def save_leads(
    db: Session,
    user_id: uuid.UUID,
    import_job_id: uuid.UUID,
    rows: list[dict[str, Any]],
    review_map: dict[str, dict[str, Any]],
) -> dict[str, int]:
    """Upsert companies and leads idempotently by dedupe key. Re-running the same file updates in place."""
    companies_by_key = {
        c.dedupe_key: c for c in db.scalars(select(Company).where(Company.user_id == user_id)).all()
    }
    leads_by_key = {
        l.dedupe_key: l for l in db.scalars(select(Lead).where(Lead.user_id == user_id)).all()
    }
    companies_created = companies_updated = 0
    created_rows = updated_rows = 0
    flagged = 0

    for row in rows:
        comp_key = row["company_key"]
        company = companies_by_key.get(comp_key)
        if company is None:
            company = Company(
                user_id=user_id,
                name=row["company_name"],
                normalized_name=normalize_company_name(row["company_name"]),
                website=row["company_website"],
                domain=row["domain"],
                industry=row["industry"],
                company_size=row["company_size"],
                country=row["country"],
                dedupe_key=comp_key,
                needs_review=row["lead_key"] in review_map,
            )
            if row["lead_key"] in review_map:
                flagged += 1
            db.add(company)
            db.flush()
            companies_by_key[comp_key] = company
            companies_created += 1
        else:
            changed = False
            company_fields = {"website": "company_website", "domain": "domain", "industry": "industry", "company_size": "company_size", "country": "country"}
            for field, row_key in company_fields.items():
                value = row.get(row_key)
                if value and getattr(company, field) != value:
                    setattr(company, field, value)
                    changed = True
            if row["lead_key"] in review_map and not company.needs_review:
                company.needs_review = True
                changed = True
                flagged += 1
            if changed:
                companies_updated += 1

        lead = leads_by_key.get(row["lead_key"])
        if lead is None:
            lead = Lead(
                user_id=user_id,
                company_id=company.id,
                import_job_id=import_job_id,
                contact_name=row["contact_name"],
                contact_email=row["contact_email"],
                original_contact_email=row["original_contact_email"],
                job_title=row["job_title"],
                linkedin_url=row["linkedin_url"],
                source=row["source"],
                original_data=row["original_data"],
                needs_review=row["lead_key"] in review_map,
                dedupe_key=row["lead_key"],
            )
            db.add(lead)
            leads_by_key[row["lead_key"]] = lead
            created_rows += 1
        else:
            changed = False
            for field in ("contact_name", "contact_email", "job_title", "linkedin_url", "source"):
                value = row[field]
                if value and getattr(lead, field) != value:
                    setattr(lead, field, value)
                    changed = True
            if changed:
                updated_rows += 1

    db.flush()
    return {
        "companies_created": companies_created,
        "companies_updated": companies_updated,
        "companies_flagged": flagged,
        "created_rows": created_rows,
        "updated_rows": updated_rows,
    }
