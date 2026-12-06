"""AI preference schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


class AIPreferenceOut(BaseModel):
    default_model: str | None = None
    temperature: float = 0.2
    effective_model: str
    is_default: bool


class AIPreferenceUpdate(BaseModel):
    default_model: str | None = Field(default=None, max_length=128)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)


__all__ = ["AIPreferenceOut", "AIPreferenceUpdate"]
