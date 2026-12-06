"""Parse an uploaded PDF template into a JSON-serialisable schema."""

from __future__ import annotations

import re
from pathlib import Path

from pypdf import PdfReader

from app.core.errors import UnsupportedMediaTypeError

PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.\- ]{1,64}?)\s*\}\}")


def parse_pdf(path: Path) -> dict:
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:  # noqa: BLE001
                raise UnsupportedMediaTypeError(
                    "Encrypted PDF templates are not supported"
                ) from exc
        pages: list[dict] = []
        placeholders: list[dict] = []
        for index, page in enumerate(reader.pages):
            try:
                text = page.extract_text() or ""
            except Exception:  # noqa: BLE001 - tolerate broken pages
                text = ""
            for match in PLACEHOLDER_RE.finditer(text):
                placeholders.append({"page": index, "text": match.group(0).strip()})
            pages.append({"page": index, "text": text.strip()})
    except UnsupportedMediaTypeError:
        raise
    except Exception as exc:  # noqa: BLE001 - pypdf raises many types
        raise UnsupportedMediaTypeError("File is not a readable .pdf document") from exc

    return {
        "format": "pdf",
        "page_count": len(pages),
        "pages": pages,
        "placeholders": placeholders,
        "required_fields": [],
    }


__all__ = ["parse_pdf"]
