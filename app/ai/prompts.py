"""Prompt construction for the 9Router chat completions API."""

from __future__ import annotations

import json
from typing import Any

from app.storage.schema_store import summarise

_SYSTEM_BASE = (
    "You are a document-generation assistant. You analyse a document template schema "
    "and raw user data, then answer with a SINGLE JSON object only. "
    "Never wrap the JSON in markdown fences, never add commentary, never invent fields. "
    "Reply in the language of the user instructions."
)

_ANALYSIS_CONTRACT = """Return JSON with exactly this shape:
{
  "proposed_mapping": [{"target": "string", "source": "string", "transform": null, "note": null}],
  "clarification_questions": [
    {"id": "q1", "question": "string", "kind": "choice|text|number|date_format|currency_format",
     "options": ["a", "b"], "default": "a"}
  ],
  "assumptions": ["string"]
}
Rules:
- "target" is a concrete template location such as "slides[2].placeholder:body" or "Sheet1!B2".
- "source" is a field/column from the raw data (use dotted paths for nested objects).
- "transform" is one of: null, "currency_idr", "date_dmy", "uppercase", "sum", "percentage".
- Ask at most 5 clarification questions, only when genuinely ambiguous. Empty list is allowed."""

_FINAL_CONTRACT = """Return JSON with exactly this shape:
{
  "document_title": "string",
  "sections": [{"heading": "string", "paragraphs": ["string"],
                "bullets": ["string"], "table_ref": null}],
  "tables": [{"name": "string", "columns": ["string"], "rows": [["value"]]}],
  "key_values": [{"label": "string", "value": "string", "target_ref": "Sheet1!B2"}],
  "notes": ["string"]
}
Rules:
- Every table in the template schema MUST appear in "tables" with the exact same column names.
- All required fields listed in the template schema MUST be present in the output.
- Keep values as strings/numbers matching the raw data; do not fabricate amounts.
- "target_ref" is only needed for spreadsheet cells such as "Sheet1!B2"."""


def _compact(payload: Any, limit: int = 6000) -> str:
    text = json.dumps(payload, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + "... (truncated)"


def build_analysis_messages(
    template_schema: dict,
    user_instructions: str,
    raw_data_summary: Any,
) -> list[dict]:
    summary = (
        raw_data_summary if isinstance(raw_data_summary, dict) else summarise(raw_data_summary)
    )
    return [
        {"role": "system", "content": f"{_SYSTEM_BASE}\n\n{_ANALYSIS_CONTRACT}"},
        {
            "role": "user",
            "content": (
                "TEMPLATE SCHEMA:\n"
                f"{_compact(template_schema)}\n\n"
                "RAW DATA SUMMARY:\n"
                f"{_compact(summary)}\n\n"
                "USER INSTRUCTIONS:\n"
                f"{user_instructions or '(none provided)'}"
            ),
        },
    ]


def build_final_messages(
    template_schema: dict,
    mapping: Any,
    answers: Any,
    raw_data_summary: Any,
) -> list[dict]:
    summary = (
        raw_data_summary if isinstance(raw_data_summary, dict) else summarise(raw_data_summary)
    )
    return [
        {"role": "system", "content": f"{_SYSTEM_BASE}\n\n{_FINAL_CONTRACT}"},
        {
            "role": "user",
            "content": (
                "TEMPLATE SCHEMA:\n"
                f"{_compact(template_schema)}\n\n"
                "CONFIRMED MAPPING:\n"
                f"{_compact(mapping)}\n\n"
                "USER ANSWERS TO CLARIFICATIONS:\n"
                f"{_compact(answers or {})}\n\n"
                "RAW DATA SUMMARY:\n"
                f"{_compact(summary)}"
            ),
        },
    ]


def build_repair_message(errors: list[str], kind: str) -> dict:
    contract = _FINAL_CONTRACT if kind == "final" else _ANALYSIS_CONTRACT
    return {
        "role": "user",
        "content": (
            "Your previous answer was rejected. Fix it and reply with corrected JSON only.\n"
            "Validation errors:\n- " + "\n- ".join(errors[:10]) + f"\n\nContract:\n{contract}"
        ),
    }
