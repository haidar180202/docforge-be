"""Template parser dispatch."""

from __future__ import annotations

from pathlib import Path

from app.core.errors import UnsupportedMediaTypeError
from app.templates.parser.pdf_parser import parse_pdf
from app.templates.parser.pptx_parser import parse_pptx
from app.templates.parser.xlsx_parser import parse_xlsx

_PARSERS = {
    "pdf": parse_pdf,
    "pptx": parse_pptx,
    "xlsx": parse_xlsx,
}


def parse_template(path: Path | str, fmt: str) -> dict:
    """Parse a stored template file into a schema dict."""
    key = (fmt or "").lower().lstrip(".")
    parser = _PARSERS.get(key)
    if parser is None:
        raise UnsupportedMediaTypeError(f"No parser for format '{fmt}'")
    return parser(Path(path))


def summarise_schema(schema: dict) -> dict:
    """Small, response-friendly summary of a parsed schema."""
    fmt = schema.get("format")
    if fmt == "pptx":
        texts = sum(len(slide.get("texts", [])) for slide in schema.get("slides", []))
        return {
            "format": "pptx",
            "slide_count": schema.get("slide_count", 0),
            "text_count": texts,
            "table_count": len(schema.get("tables", [])),
            "placeholder_count": len(schema.get("placeholders", [])),
        }
    if fmt == "xlsx":
        sheets = schema.get("sheets", [])
        return {
            "format": "xlsx",
            "sheet_count": len(sheets),
            "sheet_names": [sheet.get("name") for sheet in sheets],
            "columns": sorted({header for sheet in sheets for header in sheet.get("headers", [])}),
        }
    if fmt == "pdf":
        return {
            "format": "pdf",
            "page_count": schema.get("page_count", 0),
            "placeholder_count": len(schema.get("placeholders", [])),
            "has_text": any(page.get("text") for page in schema.get("pages", [])),
        }
    return {"format": fmt}


__all__ = ["parse_template", "summarise_schema"]
