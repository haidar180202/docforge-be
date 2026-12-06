"""PPTX rendering on top of the user's own template (python-pptx).

Rules (DEF-02):
* ``document_title`` always replaces the text of slide 0's title shape.
* Section bodies are written to a *body* frame, never to the title frame.
* If a slide has no usable body frame, a textbox is added (no layout damage).
"""

from __future__ import annotations

import re
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.util import Inches, Pt

from app.ai.schemas import FinalPayload, Table

PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.\- ]{1,64}?)\s*\}\}")

TITLE_TYPES = {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE}
BODY_TYPES = {
    PP_PLACEHOLDER.BODY,
    PP_PLACEHOLDER.OBJECT,
    PP_PLACEHOLDER.SUBTITLE,
    PP_PLACEHOLDER.VERTICAL_BODY,
    PP_PLACEHOLDER.VERTICAL_OBJECT,
}

DEFAULT_BODY_BOX = (Inches(0.6), Inches(1.8), Inches(9), Inches(4.8))


def _blank_layout(prs: Presentation):
    layouts = prs.slide_layouts
    return layouts[6] if len(layouts) > 6 else layouts[-1]


def _area(shape) -> int:
    return int(getattr(shape, "width", 0) or 0) * int(getattr(shape, "height", 0) or 0)


def _text_shapes(slide) -> list:
    return [shape for shape in slide.shapes if getattr(shape, "has_text_frame", False)]


def _placeholder_shape(slide, types: set):
    for shape in slide.shapes:
        if not getattr(shape, "is_placeholder", False):
            continue
        try:
            if shape.placeholder_format.type in types:
                return shape
        except (AttributeError, ValueError):  # pragma: no cover - exotic shapes
            continue
    return None


def _same_shape(left, right) -> bool:
    """python-pptx yields fresh proxies per access — compare by shape id."""
    if left is right:
        return True
    return getattr(left, "shape_id", None) == getattr(right, "shape_id", None)


def _title_shape(slide):
    """The slide's title placeholder, else its largest text shape."""
    shape = _placeholder_shape(slide, TITLE_TYPES)
    if shape is not None:
        return shape
    candidates = _text_shapes(slide)
    return max(candidates, key=_area) if candidates else None


def _body_shape(slide, title_shape):
    """A body frame on ``slide`` that is NOT the title frame."""
    shape = _placeholder_shape(slide, BODY_TYPES)
    if shape is not None and not _same_shape(shape, title_shape):
        return shape
    candidates = [item for item in _text_shapes(slide) if not _same_shape(item, title_shape)]
    return max(candidates, key=_area) if candidates else None


def _placeholder_values(payload: FinalPayload) -> dict[str, str]:
    values: dict[str, str] = {}
    for item in payload.key_values:
        if item.value is not None:
            values[item.label.strip().lower()] = str(item.value)
    if payload.document_title:
        for alias in ("title", "judul", "document_title"):
            values.setdefault(alias, payload.document_title)
    return values


def _replace_in_shape(shape, values: dict[str, str]) -> None:
    if not getattr(shape, "has_text_frame", False):
        return
    for paragraph in shape.text_frame.paragraphs:
        for run in paragraph.runs:
            if "{{" not in run.text:
                continue

            def _sub(match: re.Match, _values=values) -> str:
                key = match.group(1).strip().lower()
                return _values.get(key, match.group(0))

            run.text = PLACEHOLDER_RE.sub(_sub, run.text)


def _set_title(shape, text: str) -> None:
    """Replace the whole title frame — the old template title must disappear."""
    frame = shape.text_frame
    frame.word_wrap = True
    frame.text = ""
    paragraph = frame.paragraphs[0]
    paragraph.text = text
    for run in paragraph.runs:
        run.font.size = Pt(32)
        run.font.bold = True


def _write_body(shape, heading: str | None, paragraphs: list[str], bullets: list[str]) -> None:
    frame = shape.text_frame
    frame.word_wrap = True
    frame.text = ""

    lines: list[tuple[str, bool, int]] = []
    if heading:
        lines.append((heading, True, 20))
    lines.extend((text, False, 14) for text in paragraphs)
    lines.extend((f"- {text}", False, 14) for text in bullets)
    if not lines:
        return

    for index, (text, bold, size) in enumerate(lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = text
        for run in paragraph.runs:
            run.font.size = Pt(size)
            run.font.bold = bold


def _fill_table(table_shape, table: Table) -> None:
    grid = table_shape.table
    for column_index, column in enumerate(table.columns):
        if column_index < len(grid.columns):
            grid.cell(0, column_index).text = str(column)
    for row_index, row in enumerate(table.rows, start=1):
        if row_index >= len(grid.rows):
            break
        for column_index, value in enumerate(row):
            if column_index >= len(grid.columns):
                break
            grid.cell(row_index, column_index).text = "" if value is None else str(value)


def _first_table_shape(slide):
    for shape in slide.shapes:
        if getattr(shape, "has_table", False):
            return shape
    return None


def _add_table_slide(prs: Presentation, table: Table) -> None:
    slide = prs.slides.add_slide(_blank_layout(prs))
    title_box = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9), Inches(0.8))
    _set_title(title_box, table.name)

    row_count = max(len(table.rows) + 1, 2)
    column_count = max(len(table.columns), 1)
    height = Inches(0.35 * row_count)
    shape = slide.shapes.add_table(
        row_count, column_count, Inches(0.5), Inches(1.3), Inches(9), height
    )
    _fill_table(shape, table)


def _apply_title(prs: Presentation, document_title: str) -> None:
    """Put ``document_title`` on slide 0, or create a title slide if needed."""
    if not prs.slides:
        slide = prs.slides.add_slide(_blank_layout(prs))
        box = slide.shapes.add_textbox(Inches(0.6), Inches(0.5), Inches(9), Inches(1.2))
        _set_title(box, document_title)
        return
    slide = prs.slides[0]
    title_shape = _title_shape(slide)
    if title_shape is None:
        title_shape = slide.shapes.add_textbox(Inches(0.6), Inches(0.4), Inches(9), Inches(1))
    _set_title(title_shape, document_title)


def _body_for_section(prs: Presentation, index: int):
    """Return a body frame for section ``index``, adding slides/boxes as needed."""
    if index < len(prs.slides):
        slide = prs.slides[index]
        title_shape = _title_shape(slide)
        body = _body_shape(slide, title_shape)
        if body is None:
            body = slide.shapes.add_textbox(*DEFAULT_BODY_BOX)
        return body
    slide = prs.slides.add_slide(_blank_layout(prs))
    return slide.shapes.add_textbox(*DEFAULT_BODY_BOX)


def render_pptx(
    *,
    template_path: Path | None,
    template_schema: dict,
    payload: FinalPayload,
    out_path: Path,
) -> Path:
    if template_path is not None and Path(template_path).exists():
        prs = Presentation(str(template_path))
    else:
        prs = Presentation()

    values = _placeholder_values(payload)
    for slide in prs.slides:
        for shape in slide.shapes:
            _replace_in_shape(shape, values)

    if payload.document_title:
        _apply_title(prs, payload.document_title)

    for index, section in enumerate(payload.sections):
        body = _body_for_section(prs, index)
        _write_body(body, section.heading, section.paragraphs, section.bullets)

    for index, table in enumerate(payload.tables):
        target = None
        if index < len(prs.slides):
            target = _first_table_shape(prs.slides[index])
        if target is not None:
            _fill_table(target, table)
        else:
            _add_table_slide(prs, table)

    if payload.notes:
        slide = prs.slides.add_slide(_blank_layout(prs))
        head = slide.shapes.add_textbox(Inches(0.6), Inches(0.4), Inches(9), Inches(0.8))
        _set_title(head, "Notes")
        body = slide.shapes.add_textbox(*DEFAULT_BODY_BOX)
        _write_body(body, None, payload.notes, [])

    if not prs.slides:
        slide = prs.slides.add_slide(_blank_layout(prs))
        box = slide.shapes.add_textbox(Inches(0.6), Inches(0.6), Inches(9), Inches(2))
        box.text_frame.text = payload.document_title or "Document"

    prs.save(str(out_path))
    return out_path


__all__ = ["render_pptx"]
