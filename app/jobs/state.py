"""Job state machine — the only place status transitions are allowed."""

from __future__ import annotations

from app.core.errors import ConflictError
from app.db.models import GenerationJob, JobStatus

ALLOWED_TRANSITIONS: dict[JobStatus, set[JobStatus]] = {
    JobStatus.draft: {JobStatus.analyzing},
    JobStatus.analyzing: {JobStatus.awaiting_confirmation, JobStatus.failed},
    JobStatus.awaiting_confirmation: {
        JobStatus.rendering,
        JobStatus.cancelled,
        JobStatus.failed,
    },
    JobStatus.rendering: {JobStatus.completed, JobStatus.failed},
    JobStatus.completed: set(),
    JobStatus.failed: set(),
    JobStatus.cancelled: set(),
}

TERMINAL_STATUSES = {JobStatus.completed, JobStatus.failed, JobStatus.cancelled}


def can_transition(current: JobStatus, new_status: JobStatus) -> bool:
    if isinstance(current, str):
        current = JobStatus(current)
    if isinstance(new_status, str):
        new_status = JobStatus(new_status)
    return new_status in ALLOWED_TRANSITIONS.get(current, set())


def transition(
    job: GenerationJob,
    new_status: JobStatus | str,
    *,
    error_code: str | None = None,
    error_message: str | None = None,
) -> GenerationJob:
    """Move ``job`` to ``new_status`` or raise ``ConflictError``."""
    target = JobStatus(new_status) if isinstance(new_status, str) else new_status
    current = JobStatus(job.status) if isinstance(job.status, str) else job.status
    if not can_transition(current, target):
        raise ConflictError(
            f"Illegal status transition {current.value} -> {target.value}",
            details={"from": current.value, "to": target.value},
        )
    job.status = target
    if target is JobStatus.failed:
        job.error_code = error_code or "internal_error"
        job.error_message = error_message or "Job failed"
    return job


__all__ = ["ALLOWED_TRANSITIONS", "TERMINAL_STATUSES", "can_transition", "transition"]
