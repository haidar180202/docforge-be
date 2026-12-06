"""Per-user AI preferences."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.core.config import settings
from app.core.deps import CurrentUser, DbSession
from app.db.models import UserAIPreference
from app.preferences.schemas import AIPreferenceOut, AIPreferenceUpdate

router = APIRouter()


def _get_or_create(db, user_id: str) -> UserAIPreference:
    preference = db.scalar(select(UserAIPreference).where(UserAIPreference.user_id == user_id))
    if preference is None:
        preference = UserAIPreference(user_id=user_id, temperature=0.2)
        db.add(preference)
        db.commit()
        db.refresh(preference)
    return preference


def _serialise(preference: UserAIPreference) -> AIPreferenceOut:
    return AIPreferenceOut(
        default_model=preference.default_model,
        temperature=preference.temperature,
        effective_model=preference.default_model or settings.ninerouter_default_model,
        is_default=preference.default_model is None,
    )


@router.get("/ai", response_model=AIPreferenceOut)
def get_ai_preference(current_user: CurrentUser, db: DbSession) -> AIPreferenceOut:
    return _serialise(_get_or_create(db, current_user.id))


@router.put("/ai", response_model=AIPreferenceOut)
def update_ai_preference(
    payload: AIPreferenceUpdate, current_user: CurrentUser, db: DbSession
) -> AIPreferenceOut:
    preference = _get_or_create(db, current_user.id)
    changes = payload.model_dump(exclude_unset=True)
    if "default_model" in changes:
        value = changes["default_model"]
        preference.default_model = (
            value.strip() if isinstance(value, str) and value.strip() else None
        )
    if "temperature" in changes and changes["temperature"] is not None:
        preference.temperature = float(changes["temperature"])
    db.commit()
    db.refresh(preference)
    return _serialise(preference)


__all__ = ["router"]
