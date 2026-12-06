"""PDF rendering with ReportLab platypus (no system libraries required)."""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.ai.schemas import FinalPayload

PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN = 18 * mm
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "DocTitle", parent=base["Title"], fontName="Helvetica-Bold", fontSize=20, leading=24
        ),
        "heading": ParagraphStyle(
            "DocHeading",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=13,
            leading=16,
            spaceBefore=10,
            spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "DocBody", parent=base["BodyText"], fontName="Helvetica", fontSize=10, leading=14
        ),
        "small": ParagraphStyle(
            "DocSmall",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=8,
            leading=11,
            textColor=colors.HexColor("#555555"),
        ),
    }


def _column_widths(table_columns: list[str], rows: list[list], available: float) -> list[float]:
    if not table_columns:
        return []
    weights: list[float] = []
    for index, column in enumerate(table_columns):
        longest = len(str(column))
        for row in rows[:50]:
            if index < len(row) and row[index] is not None:
                longest = max(longest, len(str(row[index])))
        weights.append(max(longest, 6))
    total = sum(weights) or 1
    return [available * weight / total for weight in weights]


def _header_footer(canvas, doc, title: str) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#666666"))
    if title:
        canvas.drawString(MARGIN, PAGE_HEIGHT - 10 * mm, title[:90])
    canvas.drawRightString(PAGE_WIDTH - MARGIN, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def render_pdf(
    *,
    template_path: Path | None,
    template_schema: dict,
    payload: FinalPayload,
    out_path: Path,
) -> Path:
    styles = _styles()
    title = payload.document_title or ""
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=22 * mm,
        bottomMargin=18 * mm,
        title=title or "Document",
        author="docforge",
    )
    story: list = []
    if title:
        story.append(Paragraph(escape(title), styles["title"]))
        story.append(Spacer(1, 8))

    for section in payload.sections:
        if section.heading:
            story.append(Paragraph(escape(section.heading), styles["heading"]))
        for paragraph in section.paragraphs:
            story.append(Paragraph(escape(paragraph), styles["body"]))
            story.append(Spacer(1, 4))
        if section.bullets:
            items = [
                ListItem(Paragraph(escape(text), styles["body"]), leftIndent=12)
                for text in section.bullets
            ]
            story.append(ListFlowable(items, bulletType="bullet", start="circle", leftIndent=14))
            story.append(Spacer(1, 6))
        story.append(Spacer(1, 4))

    for table in payload.tables:
        if not table.columns:
            continue
        data = [[Paragraph(escape(str(column)), styles["body"]) for column in table.columns]]
        for row in table.rows:
            cells = list(row) + [None] * (len(table.columns) - len(row))
            data.append(
                [
                    Paragraph(escape("" if cell is None else str(cell)), styles["body"])
                    for cell in cells[: len(table.columns)]
                ]
            )
        widths = _column_widths(table.columns, table.rows, CONTENT_WIDTH)
        flow = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
        flow.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef7")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9aa7b5")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(Paragraph(escape(table.name), styles["heading"]))
        story.append(flow)
        story.append(Spacer(1, 8))

    for item in payload.key_values:
        label = escape(f"{item.label}: {'' if item.value is None else item.value}")
        story.append(Paragraph(label, styles["body"]))

    if payload.notes:
        story.append(Spacer(1, 8))
        story.append(Paragraph("Notes", styles["heading"]))
        for note in payload.notes:
            story.append(Paragraph(escape(f"- {note}"), styles["small"]))

    if not story:
        story.append(Paragraph(escape(template_schema.get("format", "Document")), styles["title"]))
        story.append(Paragraph("No content was provided for this document.", styles["body"]))

    footer_title = title
    doc.build(
        story,
        onFirstPage=lambda canvas, doc_: _header_footer(canvas, doc_, footer_title),
        onLaterPages=lambda canvas, doc_: _header_footer(canvas, doc_, footer_title),
    )
    return out_path


__all__ = ["render_pdf", "PageBreak"]
