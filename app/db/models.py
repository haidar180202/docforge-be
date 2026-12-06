"""SQLAlchemy 2.0 ORM models: users, user_ai_preferences, templates, generation_jobs."""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(UTC)


class OutputFormat(enum.StrEnum):
    pdf = "pdf"
    pptx = "pptx"
    xlsx = "xlsx"


class JobStatus(enum.StrEnum):
    draft = "draft"
    analyzing = "analyzing"
    awaiting_confirmation = "awaiting_confirmation"
    rendering = "rendering"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, server_default=None, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    preferences: Mapped[UserAIPreference | None] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    templates: Mapped[list[Template]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    jobs: Mapped[list[GenerationJob]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class UserAIPreference(TimestampMixin, Base):
    __tablename__ = "user_ai_preferences"
    __table_args__ = (Index("ix_user_ai_preferences_user_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    default_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.2)

    user: Mapped[User] = relationship(back_populates="preferences")


class Template(TimestampMixin, Base):
    __tablename__ = "templates"
    __table_args__ = (Index("ix_templates_user_id_created_at", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    output_format: Mapped[OutputFormat] = mapped_column(
        SAEnum(OutputFormat, name="output_format", native_enum=False, length=16), nullable=False
    )
    source_file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    parsed_schema_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    user: Mapped[User] = relationship(back_populates="templates")
    jobs: Mapped[list[GenerationJob]] = relationship(
        back_populates="template", cascade="all, delete-orphan"
    )


class GenerationJob(TimestampMixin, Base):
    __tablename__ = "generation_jobs"
    __table_args__ = (
        Index("ix_generation_jobs_user_id_created_at", "user_id", "created_at"),
        Index("ix_generation_jobs_user_id_status", "user_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    template_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("templates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[JobStatus] = mapped_column(
        SAEnum(JobStatus, name="job_status", native_enum=False, length=32),
        nullable=False,
        default=JobStatus.draft,
        index=True,
    )
    raw_data_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    raw_data_content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    user_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposed_mapping_json: Mapped[dict | list | None] = mapped_column(JSON, nullable=True)
    clarification_questions_json: Mapped[dict | list | None] = mapped_column(JSON, nullable=True)
    assumptions_json: Mapped[dict | list | None] = mapped_column(JSON, nullable=True)
    user_answers_json: Mapped[dict | list | None] = mapped_column(JSON, nullable=True)
    final_payload_json: Mapped[dict | list | None] = mapped_column(JSON, nullable=True)
    output_file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    output_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_model_used: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ai_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    user: Mapped[User] = relationship(back_populates="jobs")
    template: Mapped[Template] = relationship(back_populates="jobs")
