"""Shared FastAPI dependencies: auth, ownership, pagination."""

from __future__ import annotations

from typing import Annotated, TypeVar

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, UnauthenticatedError
from app.core.logging import user_id_ctx
from app.core.security import decode_access_token
from app.db.models import User
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False, scheme_name="BearerAuth")

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    request: Request,
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> User:
    """Resolve the JWT subject to a live user; 401 on anything else."""
    if credentials is None or not credentials.credentials:
        raise UnauthenticatedError("Missing bearer token")
    if credentials.scheme.lower() != "bearer":
        raise UnauthenticatedError("Unsupported authentication scheme")
    payload = decode_access_token(credentials.credentials)
    user_id = payload.get("sub")
    if not user_id:
        raise UnauthenticatedError("Token is invalid")
    user = db.get(User, str(user_id))
    if user is None or not user.is_active:
        raise UnauthenticatedError("User no longer exists or is inactive")
    # Correlation for access logs (read by the request middleware).
    request.state.user_id = user.id
    user_id_ctx.set(user.id)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]

T = TypeVar("T")


def require_owned(resource: T | None, user_id: str, resource_name: str = "Resource") -> T:
    """Return the resource, or raise 404 when it is missing *or* owned by someone else."""
    if resource is None:
        raise NotFoundError(f"{resource_name} not found")
    if getattr(resource, "user_id", None) != user_id:
        raise NotFoundError(f"{resource_name} not found")
    return resource


def paginate(page: int = 1, page_size: int = 20) -> tuple[int, int]:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    return page, page_size
