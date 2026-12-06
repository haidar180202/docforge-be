"""Analysis + final-payload orchestration with a bounded repair loop."""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from app.ai.client import get_client
from app.ai.prompts import build_analysis_messages, build_final_messages, build_repair_message
from app.ai.schemas import AiCallMeta, AnalysisResult, FinalPayload
from app.core.config import settings
from app.core.errors import AiInvalidOutputError
from app.core.logging import get_logger, log_event
from app.storage.schema_store import summarise

logger = get_logger(__name__)


def _max_attempts() -> int:
    return max(settings.ai_max_repair_attempts, 0) + 1


def _summarise_errors(exc: Exception) -> list[str]:
    if isinstance(exc, ValidationError):
        return [
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        ]
    return [str(exc)]


async def analyze_document(
    *,
    template_schema: dict,
    user_instructions: str,
    raw_data: Any,
    model: str | None = None,
    temperature: float | None = None,
) -> tuple[AnalysisResult, AiCallMeta]:
    """Ask the model for a mapping proposal, repairing invalid JSON up to N times."""
    client = get_client()
    messages = build_analysis_messages(template_schema, user_instructions, summarise(raw_data))
    attempts = 0
    last_error: Exception | None = None
    total_ms = 0

    while attempts < _max_attempts():
        attempts += 1
        try:
            raw, meta = await client.chat_json(
                messages=messages, model=model, temperature=temperature, prompt_kind="analysis"
            )
        except AiInvalidOutputError as exc:
            last_error = exc
            log_event(logger, "ai.invalid_output", attempt=attempts, error_code="ai_invalid_output")
            messages = [*messages, build_repair_message(_summarise_errors(exc), "analysis")]
            continue
        total_ms += meta.get("duration_ms", 0) if isinstance(meta, dict) else getattr(meta, "duration_ms", 0)
        try:
            result = AnalysisResult.model_validate(raw)
        except ValidationError as exc:
            last_error = exc
            log_event(logger, "ai.invalid_output", attempt=attempts, error_code="ai_invalid_output")
            messages = [
                *messages,
                {"role": "assistant", "content": json.dumps(raw)[:4000]},
                build_repair_message(_summarise_errors(exc), "analysis"),
            ]
            continue
        return result, AiCallMeta(model=meta.get("model", "") if isinstance(meta, dict) else getattr(meta, "model", ""), duration_ms=total_ms, attempts=attempts)

    raise AiInvalidOutputError(
        "AI analysis output could not be validated",
        details={"attempts": attempts, "errors": _summarise_errors(last_error or Exception())},
    )


async def build_final_payload(
    *,
    template_schema: dict,
    mapping: list[dict] | dict | None,
    answers: dict | None,
    raw_data: Any,
    model: str | None = None,
    temperature: float | None = None,
) -> tuple[FinalPayload, AiCallMeta]:
    """Ask the model for the render-ready payload, repairing up to N times."""
    client = get_client()
    messages = build_final_messages(template_schema, mapping, answers, summarise(raw_data))
    attempts = 0
    last_error: Exception | None = None
    total_ms = 0

    while attempts < _max_attempts():
        attempts += 1
        try:
            raw, meta = await client.chat_json(
                messages=messages, model=model, temperature=temperature, prompt_kind="final"
            )
        except AiInvalidOutputError as exc:
            last_error = exc
            log_event(logger, "ai.invalid_output", attempt=attempts, error_code="ai_invalid_output")
            messages = [*messages, build_repair_message(_summarise_errors(exc), "final")]
            continue
        total_ms += meta.get("duration_ms", 0) if isinstance(meta, dict) else getattr(meta, "duration_ms", 0)
        try:
            payload = FinalPayload.model_validate(raw)
            payload.validate_against(template_schema)
        except (ValidationError, AiInvalidOutputError) as exc:
            last_error = exc
            log_event(logger, "ai.invalid_output", attempt=attempts, error_code="ai_invalid_output")
            messages = [
                *messages,
                {"role": "assistant", "content": json.dumps(raw)[:4000]},
                build_repair_message(_summarise_errors(exc), "final"),
            ]
            continue
        return payload, AiCallMeta(model=meta.get("model", "") if isinstance(meta, dict) else getattr(meta, "model", ""), duration_ms=total_ms, attempts=attempts)

    raise AiInvalidOutputError(
        "AI final payload could not be validated",
        details={"attempts": attempts, "errors": _summarise_errors(last_error or Exception())},
    )
