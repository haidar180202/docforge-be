"""Template upload, listing and detail endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, UploadFile, status
from sqlalchemy import func, select

from app.core.deps import CurrentUser, DbSession, require_owned
from app.core.errors import UnsupportedMediaTypeError, ValidationAppError
from app.core.logging import get_logger, log_event
from app.db.models import OutputFormat, Template
from app.storage.files import save_upload
from app.storage.paths import template_dir, template_file, to_storage_relative
from app.templates.parser import parse_template, summarise_schema
from app.templates.schemas import TemplateDetailOut, TemplateListOut, TemplateOut

logger = get_logger(__name__)
router = APIRouter()

TEMPLATE_EXTENSIONS = {"pdf", "pptx", "xlsx"}
VALID_FORMATS = {member.value for member in OutputFormat}


def _serialise(template: Template) -> TemplateOut:
    schema = template.parsed_schema_json or {}
    return TemplateOut(
        id=template.id,
        name=template.name,
        output_format=template.output_format,
        size_bytes=template.size_bytes,
        created_at=template.created_at,
        schema_summary=summarise_schema(schema) if schema else {},
    )


@router.post("", response_model=TemplateOut, status_code=status.HTTP_201_CREATED)
def create_template(
    current_user: CurrentUser,
    db: DbSession,
    name: Annotated[str, Form(min_length=1, max_length=255)],
    output_format: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
) -> TemplateOut:
    fmt = (output_format or "").strip().lower()
    if fmt not in VALID_FORMATS:
        raise ValidationAppError("output_format must be one of: pdf, pptx, xlsx")

    clean_name = (name or "").strip()
    if not clean_name:
        raise ValidationAppError("name must not be blank")

    from app.storage.files import validate_extension

    extension = validate_extension(file.filename or "", allowed=TEMPLATE_EXTENSIONS)
    if extension != fmt:
        raise ValidationAppError(
            f"File extension '.{extension}' does not match output_format '{fmt}'"
        )

    template_id = str(uuid.uuid4())
    destination = template_file(current_user.id, template_id, file.filename or f"template.{fmt}")
    saved = save_upload(file, destination)
    try:
        schema = parse_template(destination, fmt)
    except Exception:
        destination.unlink(missing_ok=True)
        raise

    template = Template(
        id=template_id,
        user_id=current_user.id,
        name=clean_name,
        output_format=OutputFormat(fmt),
        source_file_path=to_storage_relative(saved.path),
        parsed_schema_json=schema,
        size_bytes=saved.size_bytes,
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    log_event(logger, "template.created", user_id=current_user.id, format=fmt)
    return _serialise(template)


@router.get("", response_model=TemplateListOut)
def list_templates(
    current_user: CurrentUser,
    db: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> TemplateListOut:
    base = select(Template).where(Template.user_id == current_user.id)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(
        base.order_by(Template.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return TemplateListOut(items=[_serialise(row) for row in rows], total=total)


@router.get("/{template_id}", response_model=TemplateDetailOut)
def get_template(template_id: str, current_user: CurrentUser, db: DbSession) -> TemplateDetailOut:
    template = db.scalar(
        select(Template).where(Template.id == template_id, Template.user_id == current_user.id)
    )
    template = require_owned(template, current_user.id, "Template")
    base = _serialise(template)
    return TemplateDetailOut(
        **base.model_dump(),
        parsed_schema=template.parsed_schema_json,
    )


__all__ = ["router", "TEMPLATE_EXTENSIONS", "UnsupportedMediaTypeError", "template_dir"]
