"""Registration, login and profile endpoints."""

from __future__ import annotations

from fastapi import APIRouter, status
from sqlalchemy import select

from app.auth.schemas import CredentialsIn, LoginIn, TokenOut, UserOut
from app.core.deps import CurrentUser, DbSession
from app.core.errors import DuplicateResourceError, UnauthenticatedError
from app.core.logging import get_logger, log_event
from app.core.security import create_access_token, hash_password, verify_password
from app.db.models import User, UserAIPreference

logger = get_logger(__name__)
router = APIRouter()

#: Hashed once at import so a login for an unknown email still pays the scrypt cost,
#: keeping the response time indistinguishable from a wrong-password login.
_DUMMY_PASSWORD_HASH = hash_password("timing-equaliser-not-a-real-password")


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def register(payload: CredentialsIn, db: DbSession) -> TokenOut:
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise DuplicateResourceError("Email is already registered")

    user = User(email=payload.email, password_hash=hash_password(payload.password))
    db.add(user)
    db.flush()
    db.add(UserAIPreference(user_id=user.id, temperature=0.2))
    db.commit()
    db.refresh(user)

    token, expires_in = create_access_token(user.id)
    log_event(logger, "auth.register", user_id=user.id)
    return TokenOut(access_token=token, expires_in=expires_in)


@router.post("/login", response_model=TokenOut)
def login(payload: LoginIn, db: DbSession) -> TokenOut:
    user = db.scalar(select(User).where(User.email == payload.email))
    if user is None:
        verify_password(payload.password, _DUMMY_PASSWORD_HASH)
        raise UnauthenticatedError("Invalid email or password")
    if not verify_password(payload.password, user.password_hash):
        raise UnauthenticatedError("Invalid email or password")
    if not user.is_active:
        raise UnauthenticatedError("User account is inactive")
    token, expires_in = create_access_token(user.id)
    log_event(logger, "auth.login", user_id=user.id)
    return TokenOut(access_token=token, expires_in=expires_in)


@router.get("/me", response_model=UserOut)
def me(current_user: CurrentUser) -> UserOut:
    return UserOut.model_validate(current_user)


__all__ = ["router"]
