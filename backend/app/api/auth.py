"""Authentication: register, login, refresh rotation, logout, profile."""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import select

from app.core.config import get_settings
from app.core.deps import CurrentUser, DbSession
from app.core.errors import AuthError, ConflictError
from app.core.rate_limit import check_rate_limit, client_ip
from app.core.security import create_access_token, generate_refresh_token, hash_password, hash_token, verify_password
from app.models import RefreshToken, User
from app.schemas import AuthResponse, LoginRequest, LogoutRequest, RefreshRequest, RegisterRequest, TokenPair, UserOut, UserUpdate
from app.services.audit import record_audit

router = APIRouter(prefix="/auth", tags=["auth"])

# Verifying against this hash when the email is unknown keeps login timing similar for all inputs.
_DUMMY_HASH = hash_password("leadflow-dummy-password-for-timing")


def _client_key(request: Request) -> str:
    return client_ip(request)


def _issue_tokens(db, user: User) -> TokenPair:
    settings = get_settings()
    access_token = create_access_token(user.id)
    refresh_token = generate_refresh_token()
    db.add(RefreshToken(
        user_id=user.id,
        token_hash=hash_token(refresh_token),
        expires_at=datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days),
    ))
    db.commit()
    return TokenPair(access_token=access_token, refresh_token=refresh_token, expires_in=settings.access_token_expire_minutes * 60)


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, db: DbSession) -> AuthResponse:
    check_rate_limit(f"register:{_client_key(request)}")
    email = payload.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise ConflictError("An account with this email already exists", code="email_taken")
    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        sender_name=(payload.sender_name or payload.full_name).strip(),
        sender_title=payload.sender_title.strip(),
        sender_company=payload.sender_company.strip(),
    )
    db.add(user)
    db.flush()
    record_audit(db, user_id=user.id, action="auth.register", entity_type="user", entity_id=user.id)
    db.commit()
    db.refresh(user)
    tokens = _issue_tokens(db, user)
    return AuthResponse(user=UserOut.model_validate(user), tokens=tokens)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, request: Request, db: DbSession) -> AuthResponse:
    email = payload.email.strip().lower()
    check_rate_limit(f"login:{_client_key(request)}:{email}")
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        verify_password(payload.password, _DUMMY_HASH)
        raise AuthError("Invalid email or password", code="invalid_credentials")
    if not verify_password(payload.password, user.password_hash):
        raise AuthError("Invalid email or password", code="invalid_credentials")
    record_audit(db, user_id=user.id, action="auth.login", entity_type="user", entity_id=user.id)
    db.commit()
    tokens = _issue_tokens(db, user)
    return AuthResponse(user=UserOut.model_validate(user), tokens=tokens)


@router.post("/refresh", response_model=AuthResponse)
def refresh(payload: RefreshRequest, request: Request, db: DbSession) -> AuthResponse:
    check_rate_limit(f"refresh:{_client_key(request)}")
    token_hash = hash_token(payload.refresh_token)
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    now = datetime.now(timezone.utc)
    if row is None or row.revoked_at is not None:
        raise AuthError("Invalid refresh token", code="invalid_refresh_token")
    expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if expires <= now:
        raise AuthError("Refresh token has expired", code="refresh_token_expired")
    user = db.get(User, row.user_id)
    if user is None:
        raise AuthError("Invalid refresh token", code="invalid_refresh_token")
    row.revoked_at = now
    db.commit()
    tokens = _issue_tokens(db, user)
    return AuthResponse(user=UserOut.model_validate(user), tokens=tokens)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(payload: LogoutRequest, db: DbSession) -> Response:
    token_hash = hash_token(payload.refresh_token)
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    if row is not None and row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.patch("/me", response_model=UserOut)
def update_me(payload: UserUpdate, user: CurrentUser, db: DbSession) -> UserOut:
    updates = payload.model_dump(exclude_unset=True)
    for key, value in updates.items():
        if value is not None:
            setattr(user, key, value.strip())
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)
