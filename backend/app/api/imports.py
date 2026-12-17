"""CSV import endpoint. Upload creates an import job and starts the lead pipeline workflow."""
import uuid

from fastapi import APIRouter, File, Form, Query, UploadFile, status
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.deps import CurrentUser, DbSession
from app.core.errors import AppError, NotFoundError, ValidationError
from app.models import Campaign, ImportJob, WorkflowExecution
from app.schemas import ImportJobOut, ImportUploadResponse, Page
from app.services.audit import record_audit
from app.services.ingestion import inspect_csv
from app.services.workflow_engine import enqueue_execution

router = APIRouter(prefix="/imports", tags=["imports"])


@router.post("", response_model=ImportUploadResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_import(
    user: CurrentUser,
    db: DbSession,
    file: UploadFile = File(...),
    campaign_id: uuid.UUID | None = Form(default=None),
) -> ImportUploadResponse:
    settings = get_settings()
    filename = (file.filename or "upload.csv").replace("\\", "/").split("/")[-1][:255] or "upload.csv"
    if not filename.lower().endswith(".csv"):
        raise ValidationError("Only CSV files are accepted (.csv)")

    content = await file.read()
    if not content:
        raise ValidationError("The uploaded file is empty")
    if len(content) > settings.max_upload_bytes:
        raise AppError(
            f"File is too large ({len(content)} bytes). The limit is {settings.max_upload_bytes} bytes.",
            code="file_too_large",
            status_code=413,
        )
    try:
        raw = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            raw = content.decode("latin-1")
        except UnicodeDecodeError as exc:
            raise ValidationError("The file must be UTF-8 or Latin-1 encoded CSV text") from exc
    if "\x00" in raw:
        raise ValidationError("The file looks binary, not CSV text")

    info = inspect_csv(raw)
    if info["total_rows"] > settings.max_csv_rows:
        raise ValidationError(f"The file has {info['total_rows']} rows. The limit is {settings.max_csv_rows} rows per import.")
    if info["total_rows"] == 0:
        raise ValidationError("The file has a header row but no data rows")

    campaign = None
    if campaign_id is not None:
        campaign = db.scalar(select(Campaign).where(Campaign.id == campaign_id, Campaign.user_id == user.id))
        if campaign is None:
            raise NotFoundError("Campaign not found")

    job = ImportJob(user_id=user.id, filename=filename, status="processing", raw_content=raw)
    db.add(job)
    db.flush()
    context: dict = {"import_job_id": str(job.id)}
    if campaign is not None:
        context["campaign_id"] = str(campaign.id)
    execution = WorkflowExecution(
        user_id=user.id,
        workflow_type="lead_pipeline",
        status="pending",
        idempotency_key=f"import:{job.id}",
        context=context,
    )
    db.add(execution)
    db.flush()
    job.workflow_execution_id = execution.id
    record_audit(db, user_id=user.id, action="import.created", entity_type="import_job", entity_id=job.id, details={"filename": filename, "rows": info["total_rows"], "workflow_execution_id": str(execution.id)})
    db.commit()

    enqueue_execution(execution.id)

    db.expire_all()
    job = db.get(ImportJob, job.id)
    assert job is not None
    return ImportUploadResponse(import_job=ImportJobOut.model_validate(job), workflow_execution_id=execution.id)


@router.get("", response_model=Page[ImportJobOut])
def list_imports(
    user: CurrentUser,
    db: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> Page[ImportJobOut]:
    total = db.scalar(select(func.count(ImportJob.id)).where(ImportJob.user_id == user.id)) or 0
    rows = db.scalars(
        select(ImportJob).where(ImportJob.user_id == user.id).order_by(ImportJob.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return Page[ImportJobOut](items=[ImportJobOut.model_validate(j) for j in rows], total=total, page=page, page_size=page_size)


@router.get("/{import_id}", response_model=ImportJobOut)
def get_import(import_id: uuid.UUID, user: CurrentUser, db: DbSession) -> ImportJobOut:
    job = db.scalar(select(ImportJob).where(ImportJob.id == import_id, ImportJob.user_id == user.id))
    if job is None:
        raise NotFoundError("Import job not found")
    return ImportJobOut.model_validate(job)
