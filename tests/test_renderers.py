"""Renderers must produce files that the same libraries can re-open."""

from __future__ import annotations

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from pptx import Presentation
from pydantic import ValidationError
from pypdf import PdfReader

from app.ai.schemas import FinalPayload, KeyValue, Section, Table
from app.core.errors import RenderFailedError
from app.render import render


def _payload() -> FinalPayload:
    return FinalPayload(
        document_title="Laporan Triwulan",
        sections=[
            Section(
                heading="Ringkasan Eksekutif",
                paragraphs=["Pendapatan tumbuh stabil."],
                bullets=["Item A", "Item B"],
            )
        ],
        tables=[
            Table(name="Sheet1", columns=["Item", "Amount"], rows=[["Alpha", 100], ["Beta", 200]])
        ],
        key_values=[KeyValue(label="Disusun oleh", value="Tim Keuangan")],
        notes=["Angka ilustratif."],
    )


def test_pdf_is_reopenable_and_contains_text(tmp_path, make_pdf):
    out = tmp_path / "out.pdf"
    result = render(
        "pdf",
        template_path=make_pdf(),
        template_schema={"format": "pdf"},
        payload=_payload(),
        out_path=out,
    )
    assert result.size_bytes > 0
    assert len(result.sha256) == 64

    reader = PdfReader(str(out))
    assert len(reader.pages) >= 1
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Laporan Triwulan" in text
    assert "Ringkasan Eksekutif" in text
    assert "Alpha" in text


def test_pptx_is_reopenable_and_contains_content(tmp_path, make_pptx):
    out = tmp_path / "out.pptx"
    result = render(
        "pptx",
        template_path=make_pptx(["Deck", "{{body}}"]),
        template_schema={"format": "pptx"},
        payload=_payload(),
        out_path=out,
    )
    assert result.size_bytes > 0

    prs = Presentation(str(out))
    assert len(prs.slides) >= 2
    texts: list[str] = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                texts.append(shape.text_frame.text)
            if getattr(shape, "has_table", False):
                table = shape.table
                for row in table.rows:
                    texts.extend(cell.text for cell in row.cells)
    joined = "\n".join(texts)
    assert "Ringkasan Eksekutif" in joined
    assert "Alpha" in joined


def test_pptx_without_template_still_renders(tmp_path):
    out = tmp_path / "scratch.pptx"
    render(
        "pptx",
        template_path=None,
        template_schema={},
        payload=_payload(),
        out_path=out,
    )
    prs = Presentation(str(out))
    assert len(prs.slides) >= 1


def test_xlsx_is_reopenable_and_filled(tmp_path, make_xlsx):
    out = tmp_path / "out.xlsx"
    result = render(
        "xlsx",
        template_path=make_xlsx(headers=["Item", "Amount"], rows=[["old", 1]]),
        template_schema={"format": "xlsx"},
        payload=_payload(),
        out_path=out,
    )
    assert result.size_bytes > 0

    workbook = load_workbook(str(out))
    sheet = workbook["Sheet1"]
    assert sheet["A1"].value == "Item"
    assert sheet["B1"].value == "Amount"
    assert sheet["A2"].value == "Alpha"
    assert sheet["B2"].value == 100
    assert sheet["A3"].value == "Beta"


def test_xlsx_preserves_formulas_and_styles(tmp_path):
    template = tmp_path / "with_formula.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(["Item", "Amount"])
    sheet.append(["A", 1])
    sheet.append(["B", 2])
    sheet["A1"].font = Font(bold=True, size=14)
    sheet["D1"] = "=SUM(B2:B3)"
    workbook.save(str(template))

    out = tmp_path / "out.xlsx"
    render(
        "xlsx",
        template_path=template,
        template_schema={"format": "xlsx"},
        payload=_payload(),
        out_path=out,
    )

    reloaded = load_workbook(str(out))
    sheet = reloaded["Sheet1"]
    assert sheet["D1"].value == "=SUM(B2:B3)"
    assert sheet["A1"].font.bold is True
    assert sheet["A2"].value == "Alpha"


def test_xlsx_key_value_target_ref(tmp_path, make_xlsx):
    out = tmp_path / "kv.xlsx"
    payload = FinalPayload(
        document_title="KV",
        key_values=[KeyValue(label="Total", value=300, target_ref="Sheet1!D5")],
    )
    render(
        "xlsx",
        template_path=make_xlsx(),
        template_schema={},
        payload=payload,
        out_path=out,
    )
    sheet = load_workbook(str(out))["Sheet1"]
    assert sheet["D5"].value == 300


def test_unknown_format_raises(tmp_path):
    with pytest.raises(RenderFailedError):
        render(
            "docx",
            template_path=None,
            template_schema={},
            payload=_payload(),
            out_path=tmp_path / "x.docx",
        )


@pytest.mark.parametrize("fmt", ["pdf", "pptx", "xlsx"])
def test_minimal_payload_still_produces_valid_file(tmp_path, fmt, make_pptx, make_xlsx, make_pdf):
    template_map = {"pptx": make_pptx(), "xlsx": make_xlsx(), "pdf": make_pdf()}
    out = tmp_path / f"minimal.{fmt}"
    result = render(
        fmt,
        template_path=template_map[fmt],
        template_schema={},
        payload=FinalPayload(document_title="Minimal", notes=["hanya catatan"]),
        out_path=out,
    )
    assert out.exists() and result.size_bytes > 0

    if fmt == "pdf":
        assert len(PdfReader(str(out)).pages) >= 1
    elif fmt == "pptx":
        assert len(Presentation(str(out)).slides) >= 1
    else:
        assert load_workbook(str(out)).sheetnames


def test_empty_payload_is_rejected_by_contract():
    """The strict validator is the guard against empty AI output."""
    with pytest.raises(ValidationError):
        FinalPayload(notes=["hanya catatan"])
