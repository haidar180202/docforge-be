"""Template upload/list/detail schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.db.models import OutputFormat


class TemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    output_format: OutputFormat
    size_bytes: int | None = None
    created_at: datetime
    schema_summary: dict[str, Any] = {}


class TemplateDetailOut(TemplateOut):
    parsed_schema: dict[str, Any] | None = None


class TemplateListOut(BaseModel):
    items: list[TemplateOut] = []
    total: int = 0


__all__ = ["TemplateDetailOut", "TemplateListOut", "TemplateOut"]
