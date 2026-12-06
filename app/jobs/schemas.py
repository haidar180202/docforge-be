"""Job request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.db.models import JobStatus, OutputFormat


class OutputInfo(BaseModel):
    file_name: str
    size_bytes: int
    sha256: str
    download_url: str


class JobError(BaseModel):
    code: str
    message: str


class AnalyzeOut(BaseModel):
    job_id: str
    status: JobStatus
    proposed_mapping: list[dict[str, Any]] = []
    clarification_questions: list[dict[str, Any]] = []
    assumptions: list[str] = []
    ai_model_used: str | None = None


class GenerateRequest(BaseModel):
    answers: dict[str, Any] | None = None
    mapping_overrides: dict[str, Any] | list[Any] | None = None


class GenerateOut(BaseModel):
    job_id: str
    status: JobStatus
    output: OutputInfo


class JobDetailOut(BaseModel):
    job_id: str
    status: JobStatus
    template_id: str
    output_format: OutputFormat | None = None
    proposed_mapping: list[dict[str, Any]] = []
    clarification_questions: list[dict[str, Any]] = []
    assumptions: list[str] = []
    output: OutputInfo | None = None
    error: JobError | None = None
    ai_model_used: str | None = None
    created_at: datetime
    updated_at: datetime


class JobListOut(BaseModel):
    items: list[JobDetailOut] = Field(default_factory=list)
    total: int = 0


__all__ = [
    "AnalyzeOut",
    "GenerateOut",
    "GenerateRequest",
    "JobDetailOut",
    "JobListOut",
    "JobError",
    "OutputInfo",
]
