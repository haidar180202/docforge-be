"""Parse an uploaded PPTX template into a JSON-serialisable schema."""

from __future__ import annotations

import re
from pathlib import Path

from pptx import Presentation

from app.core.errors import UnsupportedMediaTypeError

PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.\- ]{1,64}?)\s*\}\}")


def _table_to_dict(shape) -> dict:
    grid = shape.table
    columns: list[str] = []
    if len(grid.rows):
        columns = [grid.cell(0, index).text.strip() for index in range(len(grid.columns))]
    rows: list[list[str]] = []
    for row_index in range(1, len(grid.rows)):
        rows.append(
            [grid.cell(row_index, index).text.strip() for index in range(len(grid.columns))]
        )
    return {"columns": columns, "rows": rows}


def parse_pptx(path: Path) -> dict:
    try:
        prs = Presentation(str(path))
    except Exception as exc:  # noqa: BLE001 - python-pptx raises many types
        raise UnsupportedMediaTypeError("File is not a readable .pptx document") from exc

    slides: list[dict] = []
    placeholders: list[dict] = []
    for index, slide in enumerate(prs.slides):
        texts: list[str] = []
        tables: list[dict] = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                text = shape.text_frame.text.strip()
                if text:
                    texts.append(text)
                    for match in PLACEHOLDER_RE.finditer(text):
                        placeholders.append({"slide": index, "text": match.group(0).strip()})
            if getattr(shape, "has_table", False):
                tables.append(_table_to_dict(shape))
        slides.append(
            {
                "index": index,
                "texts": texts,
                "tables": tables,
                "has_placeholder": any(item["slide"] == index for item in placeholders),
            }
        )

    return {
        "format": "pptx",
        "slide_count": len(slides),
        "slides": slides,
        "tables": [table for slide in slides for table in slide["tables"]],
        "placeholders": placeholders,
        "required_fields": [],
    }


__all__ = ["parse_pptx"]
