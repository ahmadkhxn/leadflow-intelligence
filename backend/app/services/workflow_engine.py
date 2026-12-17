"""Persistent, resumable workflow engine for the lead pipeline.

Every step is recorded in PostgreSQL. Steps are idempotent and can be retried:
a retry re-runs the failed step and skips steps that already succeeded.
"""
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, ConflictError, PermanentProviderError, TransientProviderError
from app.core.logging import get_logger, workflow_id_var
from app.db.session import SessionLocal
from app.models import (
    Campaign,
    Company,
    EmailDraft,
    ImportJob,
    Lead,
    ScoringProfile,
    User,
    WorkflowExecution,
    WorkflowStep,
)
from app.services import audit
from app.services.email_delivery import queue_draft_for_send
from app.services.email_generation import create_draft, get_or_create_default_campaign
from app.services.enrichment import enrich_company, has_successful_enrichment
from app.services.ingestion import clean_and_validate, detect_duplicates, save_leads
from app.services.normalization import lead_dedupe_key
from app.services.outbox import enqueue_outbox_dispatch
from app.services.scoring import get_or_create_default_profile, score_lead

logger = get_logger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class StepPaused(Exception):
    """Raised by a step that cannot continue until an external action happens."""

    def __init__(self, output: dict[str, Any]) -> None:
        super().__init__("paused")
        self.output = output


class StepContext:
    def __init__(self, db: Session, execution: WorkflowExecution) -> None:
        self.db = db
        self.execution = execution
        self.context: dict[str, Any] = dict(execution.context or {})
        self.user = db.get(User, execution.user_id)
        assert self.user is not None
        self._job: ImportJob | None = None
        self._job_loaded = False
        self._campaign: Campaign | None = None

    @property
    def job(self) -> ImportJob | None:
        if not self._job_loaded:
            job_id = self.context.get("import_job_id")
            self._job = self.db.get(ImportJob, uuid.UUID(str(job_id))) if job_id else None
            self._job_loaded = True
        return self._job

    def campaign(self) -> Campaign:
        if self._campaign is None:
            campaign_id = self.context.get("campaign_id")
            campaign = self.db.get(Campaign, uuid.UUID(str(campaign_id))) if campaign_id else None
            if campaign is None:
                campaign = get_or_create_default_campaign(self.db, self.user.id)
                self.context["campaign_id"] = str(campaign.id)
            self._campaign = campaign
        return self._campaign

    def job_leads(self) -> list[Lead]:
        job = self.job
        if job is None:
            return []
        return list(self.db.scalars(select(Lead).where(Lead.user_id == self.user.id, Lead.import_job_id == job.id)).all())


# ---------------------------------------------------------------------------
# Step implementations
# ---------------------------------------------------------------------------

def step_validate_file(ctx: StepContext) -> dict[str, Any]:
    job = ctx.job
    if job is None:
        raise PermanentProviderError("Import job was not found for this workflow")
    raw = job.raw_content or ""
    if not raw.strip():
        raise PermanentProviderError("The uploaded file is empty")
    from app.services.ingestion import inspect_csv

    info = inspect_csv(raw)
    ctx.context["columns_detected"] = info["columns_mapped"]
    return {"filename": job.filename, "size_bytes": len(raw.encode("utf-8")), **info}


def step_clean_records(ctx: StepContext) -> dict[str, Any]:
    job = ctx.job
    assert job is not None
    result = clean_and_validate(job.raw_content or "", get_settings().max_csv_rows)
    ctx.context["rows"] = result["rows"]
    ctx.context["invalid_examples"] = result["invalid_examples"]
    ctx.context["total_rows"] = result["total_rows"]
    ctx.context["invalid_rows"] = result["invalid_rows"]
    job.total_rows = result["total_rows"]
    job.invalid_rows = result["invalid_rows"]
    return {
        "columns_mapped": result["columns_mapped"],
        "total_rows": result["total_rows"],
        "valid_rows_before_dedupe": len(result["rows"]),
        "invalid_rows": result["invalid_rows"],
    }


def step_detect_duplicates(ctx: StepContext) -> dict[str, Any]:
    rows = ctx.context.get("rows", [])
    result = detect_duplicates(ctx.db, ctx.user.id, rows)
    ctx.context["rows"] = result["rows"]
    ctx.context["review_map"] = result["review_map"]
    ctx.context["duplicate_examples"] = result["duplicate_examples"]
    ctx.context["duplicate_rows"] = result["duplicate_rows"]
    return {
        "duplicate_rows": result["duplicate_rows"],
        "duplicate_examples": result["duplicate_examples"],
        "review_flags": result["review_flags"],
        "review_examples": list(result["review_map"].values())[:20],
    }


def step_save_leads(ctx: StepContext) -> dict[str, Any]:
    job = ctx.job
    assert job is not None
    rows = ctx.context.get("rows", [])
    review_map = ctx.context.get("review_map", {})
    stats = save_leads(ctx.db, ctx.user.id, job.id, rows, review_map)

    total_rows = int(ctx.context.get("total_rows", 0)) or len(rows)
    duplicate_rows = int(ctx.context.get("duplicate_rows", 0))
    invalid_rows = int(job.invalid_rows or 0)
    job.total_rows = total_rows
    job.valid_rows = stats["created_rows"] + stats["updated_rows"]
    job.invalid_rows = invalid_rows
    job.duplicate_rows = duplicate_rows
    job.created_rows = stats["created_rows"]
    job.updated_rows = stats["updated_rows"]
    job.skipped_rows = 0
    job.report = {
        "columns_detected": ctx.context.get("columns_detected", {}),
        "total_rows": total_rows,
        "valid_rows": job.valid_rows,
        "invalid_rows": invalid_rows,
        "duplicate_rows": duplicate_rows,
        "created_rows": stats["created_rows"],
        "updated_rows": stats["updated_rows"],
        "skipped_rows": 0,
        "companies_created": stats["companies_created"],
        "companies_updated": stats["companies_updated"],
        "companies_flagged_for_review": stats["companies_flagged"],
        "invalid_examples": ctx.context.get("invalid_examples", []),
        "duplicate_examples": ctx.context.get("duplicate_examples", []),
        "review_flags": ctx.context.get("review_map", {}),
    }
    job.status = "completed"
    job.completed_at = _utcnow()
    return {**stats, "report_saved": True}


def step_enrich_companies(ctx: StepContext) -> dict[str, Any]:
    leads = ctx.job_leads()
    company_ids: list[uuid.UUID] = []
    seen: set[uuid.UUID] = set()
    for lead in leads:
        if lead.company_id not in seen:
            seen.add(lead.company_id)
            company_ids.append(lead.company_id)
    enriched = skipped = failed = 0
    for company_id in company_ids:
        company = ctx.db.get(Company, company_id)
        if company is None:
            continue
        if has_successful_enrichment(ctx.db, company_id):
            skipped += 1
            continue
        try:
            enrich_company(ctx.db, company)
            ctx.db.commit()
            enriched += 1
        except TransientProviderError:
            failed += 1
            ctx.db.commit()  # keep earlier successes and the failed attempt record
            raise
        except PermanentProviderError:
            failed += 1
            ctx.db.commit()
            raise
    return {"companies_considered": len(company_ids), "companies_enriched": enriched, "companies_skipped": skipped, "records_failed": failed}


def step_calculate_scores(ctx: StepContext) -> dict[str, Any]:
    campaign = ctx.campaign()
    profile: ScoringProfile | None = None
    if campaign.scoring_profile_id:
        profile = ctx.db.get(ScoringProfile, campaign.scoring_profile_id)
    if profile is None:
        profile = get_or_create_default_profile(ctx.db, ctx.user.id)
    leads = ctx.job_leads()
    for lead in leads:
        score_lead(ctx.db, ctx.user.id, lead, profile, reuse_existing=True)
    ctx.db.flush()
    return {"leads_scored": len(leads), "profile_id": str(profile.id), "profile_name": profile.name, "profile_version": profile.version}


def step_generate_email_drafts(ctx: StepContext) -> dict[str, Any]:
    campaign = ctx.campaign()
    leads = ctx.job_leads()
    draft_ids: list[str] = []
    created = existing = 0
    for lead in leads:
        draft = ctx.db.scalar(
            select(EmailDraft).where(EmailDraft.lead_id == lead.id, EmailDraft.campaign_id == campaign.id).order_by(EmailDraft.created_at.asc()).limit(1)
        )
        if draft is None:
            draft = create_draft(ctx.db, ctx.user, lead, campaign)
            created += 1
        else:
            existing += 1
        draft_ids.append(str(draft.id))
    ctx.context["draft_ids"] = draft_ids
    return {"drafts_created": created, "drafts_existing": existing, "total": len(draft_ids), "campaign_id": str(campaign.id)}


def step_wait_for_approval(ctx: StepContext) -> dict[str, Any]:
    draft_ids = [uuid.UUID(x) for x in ctx.context.get("draft_ids", [])]
    if not draft_ids:
        return {"pending": 0, "approved": 0, "rejected": 0, "message": "No drafts to approve"}
    drafts = ctx.db.scalars(select(EmailDraft).where(EmailDraft.id.in_(draft_ids))).all()
    pending = sum(1 for d in drafts if d.status == "pending_approval")
    approved = sum(1 for d in drafts if d.status in ("approved", "queued", "sending", "sent", "failed", "unknown"))
    rejected = sum(1 for d in drafts if d.status == "rejected")
    output = {"pending": pending, "approved": approved, "rejected": rejected, "total": len(drafts)}
    if pending > 0:
        output["message"] = "Waiting for approval of pending drafts"
        raise StepPaused(output)
    return output


def step_send_approved_emails(ctx: StepContext) -> dict[str, Any]:
    draft_ids = [uuid.UUID(x) for x in ctx.context.get("draft_ids", [])]
    queued = skipped = 0
    for draft_id in draft_ids:
        draft = ctx.db.get(EmailDraft, draft_id)
        if draft is None or draft.status != "approved":
            skipped += 1
            continue
        lead = ctx.db.get(Lead, draft.lead_id)
        if lead is None:
            skipped += 1
            continue
        try:
            record, created_event = queue_draft_for_send(ctx.db, draft, lead)
            if created_event:
                queued += 1
            else:
                skipped += 1
        except AppError as exc:
            logger.warning("Could not queue draft", extra={"extra_fields": {"draft_id": str(draft_id), "error": str(exc)}})
            skipped += 1
    ctx.db.flush()
    return {"queued": queued, "skipped": skipped, "total": len(draft_ids)}


STEP_FUNCS: dict[str, Callable[[StepContext], dict[str, Any]]] = {
    "validate_file": step_validate_file,
    "clean_records": step_clean_records,
    "detect_duplicates": step_detect_duplicates,
    "save_leads": step_save_leads,
    "enrich_companies": step_enrich_companies,
    "calculate_scores": step_calculate_scores,
    "generate_email_drafts": step_generate_email_drafts,
    "wait_for_approval": step_wait_for_approval,
    "send_approved_emails": step_send_approved_emails,
}
STEP_ORDER = list(STEP_FUNCS.keys())


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

def _step_max_attempts(name: str) -> int:
    settings = get_settings()
    if name == "enrich_companies":
        return max(1, settings.enrichment_max_attempts)
    return max(1, settings.workflow_step_max_attempts)


def _fail_step(db: Session, step: WorkflowStep, ex: WorkflowExecution, message: str) -> None:
    step.status = "failed"
    step.error = message[:2000]
    step.completed_at = _utcnow()
    ex.status = "failed"
    ex.error = f"Step '{step.name}' failed: {message}"[:2000]
    ex.completed_at = _utcnow()
    audit.record_audit(db, user_id=ex.user_id, action="workflow.failed", entity_type="workflow_execution", entity_id=ex.id, details={"step": step.name, "error": message[:300]})
    db.commit()
    logger.error("Workflow failed", extra={"extra_fields": {"workflow_id": str(ex.id), "step": step.name, "error": message[:300]}})


def _run(db: Session, execution_id: uuid.UUID) -> None:
    ex = db.get(WorkflowExecution, execution_id)
    if ex is None or ex.status in ("completed", "failed", "cancelled"):
        return
    workflow_id_var.set(str(ex.id))
    settings = get_settings()
    ex.status = "running"
    ex.error = None
    if ex.started_at is None:
        ex.started_at = _utcnow()
    db.commit()

    ctx = StepContext(db, ex)
    for name in STEP_ORDER:
        db.refresh(ex)
        if ex.status == "cancelled":
            return
        step = db.scalar(select(WorkflowStep).where(WorkflowStep.workflow_execution_id == ex.id, WorkflowStep.name == name))
        if step is None:
            step = WorkflowStep(workflow_execution_id=ex.id, name=name, status="pending", attempt=0, max_attempts=_step_max_attempts(name))
            db.add(step)
            db.commit()
        if step.status in ("succeeded", "skipped"):
            continue
        ex.current_step = name
        db.commit()

        func = STEP_FUNCS[name]
        while True:
            db.refresh(ex)
            if ex.status == "cancelled":
                return
            step.status = "running"
            step.started_at = _utcnow()
            step.error = None
            step.attempt += 1
            db.commit()
            started = time.perf_counter()
            try:
                output = func(ctx) or {}
            except StepPaused as paused:
                step.status = "waiting"
                step.output_metadata = paused.output
                step.completed_at = _utcnow()
                step.duration_ms = int((time.perf_counter() - started) * 1000)
                ex.status = "waiting_approval"
                ex.current_step = name
                ex.context = dict(ctx.context)
                db.commit()
                logger.info("Workflow paused for approval", extra={"extra_fields": {"workflow_id": str(ex.id), "step": name}})
                return
            except (PermanentProviderError, AppError) as exc:
                step.duration_ms = int((time.perf_counter() - started) * 1000)
                step.retry_history = (step.retry_history or []) + [{"attempt": step.attempt, "error": str(exc)[:500], "at": _utcnow().isoformat(), "retryable": False}]
                db.commit()
                _fail_step(db, step, ex, str(exc))
                return
            except Exception as exc:  # transient or unexpected
                step.error = str(exc)[:2000]
                step.retry_history = (step.retry_history or []) + [{"attempt": step.attempt, "error": str(exc)[:500], "at": _utcnow().isoformat(), "retryable": True}]
                db.commit()
                logger.warning("Workflow step attempt failed", extra={"extra_fields": {"workflow_id": str(ex.id), "step": name, "attempt": step.attempt, "max_attempts": step.max_attempts, "error": str(exc)[:300]}})
                if step.attempt < step.max_attempts:
                    delay = settings.workflow_retry_backoff_seconds * (2 ** (step.attempt - 1))
                    if delay > 0:
                        time.sleep(min(delay, 10.0))
                    continue
                _fail_step(db, step, ex, str(exc))
                return

            step.status = "succeeded"
            step.output_metadata = output
            step.error = None
            step.completed_at = _utcnow()
            step.duration_ms = int((time.perf_counter() - started) * 1000)
            ex.context = dict(ctx.context)
            db.commit()
            break

    db.refresh(ex)
    if ex.status == "cancelled":
        return
    ex.status = "completed"
    ex.current_step = None
    ex.completed_at = _utcnow()
    if ex.started_at is not None:
        ex.duration_ms = int((ex.completed_at - ex.started_at).total_seconds() * 1000)
    audit.record_audit(db, user_id=ex.user_id, action="workflow.completed", entity_type="workflow_execution", entity_id=ex.id, details={"duration_ms": ex.duration_ms})
    db.commit()
    logger.info("Workflow completed", extra={"extra_fields": {"workflow_id": str(ex.id), "duration_ms": ex.duration_ms}})
    enqueue_outbox_dispatch(db)


def run_execution(execution_id: uuid.UUID | str, db: Session | None = None) -> None:
    execution_id = uuid.UUID(str(execution_id))
    own = db is None
    db = db or SessionLocal()
    try:
        _run(db, execution_id)
    finally:
        if own:
            db.close()


def enqueue_execution(execution_id: uuid.UUID | str) -> None:
    """Run now in eager mode, or send to the Celery worker."""
    settings = get_settings()
    if settings.celery_task_always_eager:
        run_execution(execution_id)
    else:
        from app.tasks import run_workflow_task

        run_workflow_task.delay(str(execution_id))


def pending_draft_ids(ex: WorkflowExecution) -> list[uuid.UUID]:
    return [uuid.UUID(x) for x in (ex.context or {}).get("draft_ids", [])]


def check_waiting_approval(db: Session, ex: WorkflowExecution) -> int:
    ids = pending_draft_ids(ex)
    if not ids:
        return 0
    drafts = db.scalars(select(EmailDraft).where(EmailDraft.id.in_(ids), EmailDraft.status == "pending_approval")).all()
    return len(drafts)


def maybe_resume_after_decision(db: Session, user_id: uuid.UUID) -> list[uuid.UUID]:
    """Resume waiting workflows whose drafts are all decided. Returns resumed execution ids."""
    waiting = db.scalars(
        select(WorkflowExecution).where(WorkflowExecution.user_id == user_id, WorkflowExecution.status == "waiting_approval")
    ).all()
    to_resume: list[uuid.UUID] = []
    for ex in waiting:
        if check_waiting_approval(db, ex) == 0:
            to_resume.append(ex.id)
    return to_resume


def retry_execution(db: Session, ex: WorkflowExecution) -> None:
    if ex.status != "failed":
        raise ConflictError("Only failed workflows can be retried")
    failed_step = db.scalar(
        select(WorkflowStep).where(WorkflowStep.workflow_execution_id == ex.id, WorkflowStep.status == "failed").order_by(WorkflowStep.created_at.desc()).limit(1)
    )
    if failed_step is not None:
        failed_step.status = "pending"
        failed_step.attempt = 0
        failed_step.error = None
        failed_step.started_at = None
        failed_step.completed_at = None
    ex.status = "pending"
    ex.error = None
    ex.completed_at = None
    job = None
    if (ex.context or {}).get("import_job_id"):
        job = db.get(ImportJob, uuid.UUID(str(ex.context["import_job_id"])))
        if job is not None and job.status == "failed":
            job.status = "processing"
            job.error = None
    audit.record_audit(db, user_id=ex.user_id, action="workflow.retried", entity_type="workflow_execution", entity_id=ex.id, details={"step": failed_step.name if failed_step else None})
    db.commit()


def cancel_execution(db: Session, ex: WorkflowExecution) -> None:
    if ex.status not in ("pending", "running", "waiting_approval"):
        raise ConflictError("Only pending, running or waiting workflows can be cancelled")
    ex.status = "cancelled"
    ex.completed_at = _utcnow()
    for step in ex.steps:
        if step.status in ("pending", "running", "waiting"):
            step.status = "cancelled"
            step.completed_at = _utcnow()
    audit.record_audit(db, user_id=ex.user_id, action="workflow.cancelled", entity_type="workflow_execution", entity_id=ex.id)
    db.commit()


def resume_execution(db: Session, ex: WorkflowExecution) -> None:
    if ex.status != "waiting_approval":
        raise ConflictError("Workflow is not waiting for approval")
    pending = check_waiting_approval(db, ex)
    if pending > 0:
        raise ConflictError(f"{pending} draft(s) are still pending approval")
    ex.status = "pending"
    audit.record_audit(db, user_id=ex.user_id, action="workflow.resumed", entity_type="workflow_execution", entity_id=ex.id)
    db.commit()
