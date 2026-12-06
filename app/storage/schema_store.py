"""Read user raw data (JSON / CSV / text) into plain Python structures."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from app.core.errors import ValidationAppError
from app.storage.files import read_bytes


def parse_json_text(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationAppError(f"Invalid JSON payload: {exc.msg}") from exc


def parse_csv_text(text: str) -> list[dict[str, str]]:
    try:
        reader = csv.DictReader(io.StringIO(text))
        rows = [dict(row) for row in reader]
    except csv.Error as exc:
        raise ValidationAppError("Invalid CSV payload") from exc
    if not rows:
        raise ValidationAppError("CSV payload has no data rows")
    return rows


def summarise(data: Any, max_items: int = 5) -> dict[str, Any]:
    """Compact description handed to the LLM so prompts stay small."""
    if isinstance(data, list):
        sample = data[:max_items]
        columns: list[str] = []
        if sample and isinstance(sample[0], dict):
            seen: list[str] = []
            for row in sample:
                for key in row:
                    if key not in seen:
                        seen.append(key)
            columns = seen
        return {
            "kind": "list",
            "count": len(data),
            "columns": columns,
            "sample": sample,
        }
    if isinstance(data, dict):
        return {
            "kind": "object",
            "keys": list(data.keys()),
            "sample": {k: data[k] for k in list(data)[:max_items]},
        }
    return {"kind": type(data).__name__, "sample": data}


def load_raw_data(path: Path, content_type: str | None = None) -> Any:
    """Load a stored raw-data file based on extension / content type."""
    suffix = path.suffix.lower()
    raw = read_bytes(path).decode("utf-8", errors="replace")
    if suffix in (".json",) or (content_type or "").startswith("application/json"):
        return parse_json_text(raw)
    if suffix == ".csv" or (content_type or "").startswith("text/csv"):
        return parse_csv_text(raw)
    return {"text": raw}


def load_raw_data_from_text(text: str) -> Any:
    """Accept a JSON object/array or CSV-ish text coming from a form field."""
    stripped = text.strip()
    if not stripped:
        raise ValidationAppError("Raw data is empty")
    if stripped[0] in "[{":
        return parse_json_text(stripped)
    return parse_csv_text(stripped)


def dump_json(path: Path, data: Any) -> Path:
    from app.storage.files import atomic_write_bytes

    return atomic_write_bytes(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
