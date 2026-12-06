"""Job endpoints: synchronous analysis, generation and artefact download."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Body, File, Form, Query, Request, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.orchestrator import analyze_document, build_final_payload
from app.core.deps import CurrentUser, DbSession, require_owned
from app.core.errors import AppError, ConflictError, NotFoundError, ValidationAppError
from app.core.logging import get_logger, job_id_ctx, log_event
from app.db.models import GenerationJob, JobStatus, Template, UserAIPreference
from app.jobs.schemas import (
    AnalyzeOut,
    GenerateOut,
    GenerateRequest,
    JobDetailOut,
    JobError,
    JobListOut,
    OutputInfo,
)
from app.jobs.state import TERMINAL_STATUSES, transition
from app.render import render
from app.storage.files import atomic_write_bytes, save_upload, sha256_file, validate_extension
from app.storage.paths import (
    from_storage_relative,
    output_file,
    raw_data_path,
    safe_filename,
    to_storage_relative,
)
from app.storage.schema_store import load_raw_data, load_raw_data_from_text
from app.templates.parser import summarise_schema

logger = get_logger(__name__)
router = APIRouter()

RAW_EXTENSIONS = {"csv", "json", "txt", "xlsx"}
MEDIA_TYPES = {
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _download_url(job_id: str) -> str:
    return f"/api/v1/jobs/{job_id}/download"


def _output_info(job: GenerationJob) -> OutputInfo | None:
    if not job.output_file_path or not job.output_sha256:
        return None
    path = Path(job.output_file_path)
    return OutputInfo(
        file_name=path.name,
        size_bytes=job.output_size_bytes or 0,
        sha256=job.output_sha256,
        download_url=_download_url(job.id),
    )


def _detail(job: GenerationJob, template: Template | None, db: Session) -> JobDetailOut:
    if template is None:
        template = db.get(Template, job.template_id)
    error = None
    if job.error_code:
        error = JobError(code=job.error_code, message=job.error_message or "Job failed")
    return JobDetailOut(
        job_id=job.id,
        status=job.status,
        template_id=job.template_id,
        output_format=template.output_format if template else None,
        proposed_mapping=list(job.proposed_mapping_json or []),
        clarification_questions=list(job.clarification_questions_json or []),
        assumptions=list(job.assumptions_json or []),
        output=_output_info(job),
        error=error,
        ai_model_used=job.ai_model_used,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _get_owned_job(db: Session, job_id: str, user_id: str) -> GenerationJob:
    job = db.scalar(
        select(GenerationJob).where(GenerationJob.id == job_id, GenerationJob.user_id == user_id)
    )
    return require_owned(job, user_id, "Job")


def _get_owned_template(db: Session, template_id: str, user_id: str) -> Template:
    template = db.scalar(
        select(Template).where(Template.id == template_id, Template.user_id == user_id)
    )
    return require_owned(template, user_id, "Template")


def _preference(db: Session, user_id: str) -> tuple[str | None, float]:
    preference = db.scalar(select(UserAIPreference).where(UserAIPreference.user_id == user_id))
    if preference is None:
        return None, 0.2
    return preference.default_model, preference.temperature


SAFE_INTERNAL_MESSAGE = "Internal error while processing the job"


def _mark_job_context(request: Request, job_id: str) -> None:
    """Correlate the access log with the job *before* any ownership/status check.

    ``request.state.job_id`` is what the HTTP middleware reads; the contextvar is a
    fallback for events logged deeper in the stack.
    """
    request.state.job_id = job_id
    job_id_ctx.set(job_id)


def _fail_job(db: Session, job_id: str | None, exc: Exception) -> None:
    """Best effort: never leave a job stuck in analyzing/rendering without error_code.

    Deliberately stores a short, safe message for unexpected exceptions so no
    traceback, path or internal detail leaks to the API consumer.
    """
    if not job_id:
        return
    code = exc.code if isinstance(exc, AppError) else "internal_error"
    message = exc.message if isinstance(exc, AppError) else SAFE_INTERNAL_MESSAGE
    try:
        db.rollback()
    except Exception:  # pragma: no cover - defensive
        return
    try:
        job = db.get(GenerationJob, job_id)
        if job is None or JobStatus(job.status) in TERMINAL_STATUSES:
            return
        if JobStatus(job.status) is JobStatus.draft:
            transition(job, JobStatus.analyzing)
        transition(job, JobStatus.failed, error_code=code, error_message=message)
        db.commit()
        log_event(logger, "job.failed", job_id=job_id, error_code=code)
    except Exception:  # pragma: no cover - last resort
        db.rollback()


def _store_raw_data(
    job: GenerationJob,
    user_id: str,
    db: Session,
    raw_file: UploadFile | None,
    raw_json: str | None,
) -> Any:
    if raw_file is not None and raw_file.filename:
        extension = validate_extension(raw_file.filename, allowed=RAW_EXTENSIONS)
        destination = raw_data_path(user_id, job.id, raw_file.filename)
        saved = save_upload(raw_file, destination)
        job.raw_data_path = to_storage_relative(saved.path)
        job.raw_data_content_type = raw_file.content_type
        db.flush()
        return load_raw_data(saved.path, raw_file.content_type)

    if raw_json and raw_json.strip():
        text = raw_json.strip()
        extension = "json" if text[0] in "[{" else "csv"
        destination = raw_data_path(user_id, job.id, f"raw.{extension}")
        atomic_write_bytes(destination, text.encode("utf-8"))
        job.raw_data_path = to_storage_relative(destination)
        job.raw_data_content_type = "application/json" if extension == "json" else "text/csv"
        db.flush()
        return load_raw_data_from_text(text)

    raise ValidationAppError("Provide either raw_file or raw_json")


@router.post("/analyze", response_model=AnalyzeOut, status_code=status.HTTP_201_CREATED)
async def analyze_job(
    request: Request,
    current_user: CurrentUser,
    db: DbSession,
    template_id: Annotated[str, Form()],
    instructions: Annotated[str, Form(min_length=1, max_length=8000)],
    raw_file: Annotated[UploadFile | None, File()] = None,
    raw_json: Annotated[str | None, Form()] = None,
) -> AnalyzeOut:
    template = _get_owned_template(db, template_id, current_user.id)
    schema = template.parsed_schema_json or {}

    has_file = raw_file is not None and bool(getattr(raw_file, "filename", None))
    has_json = bool((raw_json or "").strip())
    if has_file and has_json:
        raise ValidationAppError("Provide only one of raw_file or raw_json, not both")

    job = GenerationJob(
        user_id=current_user.id,
        template_id=template.id,
        status=JobStatus.draft,
        user_instructions=instructions,
    )
    db.add(job)
    # Persist the job shell first: if any later step blows up we must still be able
    # to record a failed job instead of losing the row on rollback (DEF-01).
    db.commit()
    db.refresh(job)
    _mark_job_context(request, job.id)
    try:
        transition(job, JobStatus.analyzing)
        raw_data = _store_raw_data(job, current_user.id, db, raw_file, raw_json)
        db.commit()
        db.refresh(job)
        log_event(logger, "job.created", user_id=current_user.id, job_id=job.id)

        model, temperature = _preference(db, current_user.id)
        result, meta = await analyze_document(
            template_schema=schema,
            user_instructions=instructions,
            raw_data=raw_data,
            model=model,
            temperature=temperature,
        )

        job.proposed_mapping_json = [item.model_dump() for item in result.proposed_mapping]
        job.clarification_questions_json = [
            item.model_dump() for item in result.clarification_questions
        ]
        job.assumptions_json = list(result.assumptions)
        job.ai_model_used = meta.model
        job.ai_duration_ms = meta.duration_ms
        transition(job, JobStatus.awaiting_confirmation)
        db.commit()
        db.refresh(job)
    except Exception as exc:
        _fail_job(db, job.id, exc)
        raise

    return AnalyzeOut(
        job_id=job.id,
        status=job.status,
        proposed_mapping=list(job.proposed_mapping_json or []),
        clarification_questions=list(job.clarification_questions_json or []),
        assumptions=list(job.assumptions_json or []),
        ai_model_used=job.ai_model_used,
    )


@router.post("/{jobId}/generate", response_model=GenerateOut)
async def generate_job(
    jobId: str,
    request: Request,
    current_user: CurrentUser,
    db: DbSession,
    payload: Annotated[GenerateRequest | None, Body()] = None,
) -> GenerateOut:
    _mark_job_context(request, jobId)
    job = _get_owned_job(db, jobId, current_user.id)
    if job.status is not JobStatus.awaiting_confirmation:
        raise ConflictError(
            f"Job is '{job.status.value}' and cannot be generated",
            details={"status": job.status.value},
        )
    template = _get_owned_template(db, job.template_id, current_user.id)

    answers = (payload.answers if payload else None) or {}
    overrides = payload.mapping_overrides if payload else None
    mapping = overrides if overrides is not None else job.proposed_mapping_json

    try:
        transition(job, JobStatus.rendering)
        db.commit()

        raw_data: Any = {}
        if job.raw_data_path:
            raw_data = load_raw_data(
                from_storage_relative(job.raw_data_path), job.raw_data_content_type
            )
        model, temperature = _preference(db, current_user.id)

        final_payload, meta = await build_final_payload(
            template_schema=template.parsed_schema_json or {},
            mapping=mapping,
            answers=answers,
            raw_data=raw_data,
            model=model,
            temperature=temperature,
        )
        job.final_payload_json = final_payload.model_dump()
        job.ai_model_used = meta.model
        job.ai_duration_ms = meta.duration_ms
        db.commit()

        fmt = template.output_format.value
        file_name = f"{safe_filename(template.name, fallback='document')}.{fmt}"
        destination = output_file(current_user.id, job.id, file_name)
        result = render(
            fmt,
            template_path=from_storage_relative(template.source_file_path),
            template_schema=template.parsed_schema_json or {},
            payload=final_payload,
            out_path=destination,
        )

        job.output_file_path = to_storage_relative(result.path)
        job.output_size_bytes = result.size_bytes
        job.output_sha256 = result.sha256
        transition(job, JobStatus.completed)
        db.commit()
        db.refresh(job)
    except Exception as exc:
        _fail_job(db, job.id, exc)
        raise

    log_event(logger, "job.completed", job_id=job.id, user_id=current_user.id)

    info = _output_info(job)
    assert info is not None
    return GenerateOut(job_id=job.id, status=job.status, output=info)


@router.get("", response_model=JobListOut)
def list_jobs(
    current_user: CurrentUser,
    db: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    job_status: Annotated[str | None, Query(alias="status")] = None,
) -> JobListOut:
    base = select(GenerationJob).where(GenerationJob.user_id == current_user.id)
    if job_status:
        try:
            base = base.where(GenerationJob.status == JobStatus(job_status))
        except ValueError as exc:
            raise ValidationAppError("Unknown status filter") from exc
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    jobs = db.scalars(
        base.order_by(GenerationJob.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    templates = {
        template.id: template
        for template in db.scalars(
            select(Template).where(Template.id.in_([job.template_id for job in jobs] or [""]))
        ).all()
    }
    return JobListOut(
        items=[_detail(job, templates.get(job.template_id), db) for job in jobs],
        total=total,
    )


@router.get("/{jobId}", response_model=JobDetailOut)
def get_job(jobId: str, request: Request, current_user: CurrentUser, db: DbSession) -> JobDetailOut:
    _mark_job_context(request, jobId)
    job = _get_owned_job(db, jobId, current_user.id)
    return _detail(job, None, db)


@router.get("/{jobId}/download")
def download_job(
    jobId: str, request: Request, current_user: CurrentUser, db: DbSession
) -> FileResponse:
    _mark_job_context(request, jobId)
    job = _get_owned_job(db, jobId, current_user.id)
    if job.status is not JobStatus.completed or not job.output_file_path:
        raise ConflictError(
            "Output is only available for completed jobs",
            details={"status": job.status.value},
        )
    path = from_storage_relative(job.output_file_path)
    if not path.exists():
        raise NotFoundError("Output file not found")

    template = db.get(Template, job.template_id)
    fmt = template.output_format.value if template else path.suffix.lstrip(".")
    return FileResponse(
        path,
        media_type=MEDIA_TYPES.get(fmt, "application/octet-stream"),
        filename=path.name,
        headers={"Content-Disposition": f'attachment; filename="{path.name}"'},
    )


__all__ = ["router", "sha256_file", "summarise_schema"]
