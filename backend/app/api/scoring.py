"""Scoring profile management and re-scoring."""
import uuid

from fastapi import APIRouter, Response, status
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select, update

from app.core.deps import CurrentUser, DbSession
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models import ScoringProfile
from app.schemas import RescoreRequest, RescoreResponse, ScoringProfileCreate, ScoringProfileOut, ScoringProfileUpdate
from app.services.audit import record_audit
from app.services.scoring import get_or_create_default_profile, rescore_leads

router = APIRouter(tags=["scoring"])


def _get_profile(db, user, profile_id: uuid.UUID) -> ScoringProfile:
    profile = db.scalar(select(ScoringProfile).where(ScoringProfile.id == profile_id, ScoringProfile.user_id == user.id))
    if profile is None:
        raise NotFoundError("Scoring profile not found")
    return profile


def _validate_weights(weights: dict[str, float]) -> dict[str, float]:
    try:
        ScoringProfileCreate(name="validation", weights=weights)
    except PydanticValidationError as exc:
        raise ValidationError("Invalid weights", details=[{"message": e["msg"]} for e in exc.errors()]) from exc
    return {k: float(v) for k, v in weights.items()}


@router.get("/scoring-profiles", response_model=list[ScoringProfileOut])
def list_profiles(user: CurrentUser, db: DbSession) -> list[ScoringProfileOut]:
    get_or_create_default_profile(db, user.id)
    db.commit()
    rows = db.scalars(select(ScoringProfile).where(ScoringProfile.user_id == user.id).order_by(ScoringProfile.is_default.desc(), ScoringProfile.created_at.asc())).all()
    return [ScoringProfileOut.model_validate(p) for p in rows]


@router.post("/scoring-profiles", response_model=ScoringProfileOut, status_code=status.HTTP_201_CREATED)
def create_profile(payload: ScoringProfileCreate, user: CurrentUser, db: DbSession) -> ScoringProfileOut:
    if db.scalar(select(ScoringProfile.id).where(ScoringProfile.user_id == user.id, ScoringProfile.name == payload.name)):
        raise ConflictError("A scoring profile with this name already exists")
    if payload.is_default:
        db.execute(update(ScoringProfile).where(ScoringProfile.user_id == user.id).values(is_default=False))
    profile = ScoringProfile(
        user_id=user.id,
        name=payload.name,
        description=payload.description,
        weights={k: float(v) for k, v in payload.weights.items()},
        criteria=payload.criteria,
        version=1,
        is_default=payload.is_default,
    )
    db.add(profile)
    db.flush()
    record_audit(db, user_id=user.id, action="scoring_profile.created", entity_type="scoring_profile", entity_id=profile.id, details={"name": profile.name})
    db.commit()
    db.refresh(profile)
    return ScoringProfileOut.model_validate(profile)


@router.patch("/scoring-profiles/{profile_id}", response_model=ScoringProfileOut)
def update_profile(profile_id: uuid.UUID, payload: ScoringProfileUpdate, user: CurrentUser, db: DbSession) -> ScoringProfileOut:
    profile = _get_profile(db, user, profile_id)
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("name") and updates["name"] != profile.name:
        if db.scalar(select(ScoringProfile.id).where(ScoringProfile.user_id == user.id, ScoringProfile.name == updates["name"], ScoringProfile.id != profile.id)):
            raise ConflictError("A scoring profile with this name already exists")
    if "weights" in updates and updates["weights"] is not None:
        updates["weights"] = _validate_weights(updates["weights"])
    for key, value in updates.items():
        if value is not None:
            setattr(profile, key, value)
    profile.version += 1
    record_audit(db, user_id=user.id, action="scoring_profile.updated", entity_type="scoring_profile", entity_id=profile.id, details={"version": profile.version, "fields": sorted(updates.keys())})
    db.commit()
    db.refresh(profile)
    return ScoringProfileOut.model_validate(profile)


@router.delete("/scoring-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile(profile_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    profile = _get_profile(db, user, profile_id)
    if profile.is_default:
        raise ConflictError("The default profile cannot be deleted")
    record_audit(db, user_id=user.id, action="scoring_profile.deleted", entity_type="scoring_profile", entity_id=profile.id)
    db.delete(profile)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/scoring-profiles/{profile_id}/set-default", response_model=ScoringProfileOut)
def set_default(profile_id: uuid.UUID, user: CurrentUser, db: DbSession) -> ScoringProfileOut:
    profile = _get_profile(db, user, profile_id)
    db.execute(update(ScoringProfile).where(ScoringProfile.user_id == user.id).values(is_default=False))
    profile.is_default = True
    record_audit(db, user_id=user.id, action="scoring_profile.set_default", entity_type="scoring_profile", entity_id=profile.id)
    db.commit()
    db.refresh(profile)
    return ScoringProfileOut.model_validate(profile)


@router.post("/scoring/rescore", response_model=RescoreResponse)
def rescore(payload: RescoreRequest, user: CurrentUser, db: DbSession) -> RescoreResponse:
    if payload.profile_id is not None:
        profile = _get_profile(db, user, payload.profile_id)
    else:
        profile = get_or_create_default_profile(db, user.id)
    count = rescore_leads(db, user.id, profile)
    record_audit(db, user_id=user.id, action="leads.rescored", entity_type="scoring_profile", entity_id=profile.id, details={"leads": count, "profile_version": profile.version})
    db.commit()
    return RescoreResponse(scored=count, profile_id=profile.id, profile_version=profile.version)
