"""XLSX rendering on top of the user's own workbook (openpyxl)."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string

from app.ai.schemas import FinalPayload, Table


def _normalise(value) -> str:
    return "" if value is None else str(value).strip().lower()


def _pick_sheet(workbook, table: Table):
    name = (table.name or "").split("!")[0].strip()
    if name and name in workbook.sheetnames:
        return workbook[name]
    for sheet in workbook.worksheets:
        if name and name.lower() == sheet.title.lower():
            return sheet
    return workbook.active


def _detect_header_row(sheet, columns: list[str]) -> int:
    wanted = {_normalise(column) for column in columns if _normalise(column)}
    if not wanted:
        return 1
    limit = min(sheet.max_row or 1, 25)
    for row_index in range(1, limit + 1):
        values = {_normalise(cell.value) for cell in sheet[row_index] if cell.value is not None}
        if values & wanted:
            return row_index
    if (sheet.max_row or 0) <= 1 and all(cell.value is None for cell in sheet[1]):
        return 1
    return (sheet.max_row or 1) + 1


def _write_table(sheet, table: Table) -> None:
    header_row = _detect_header_row(sheet, table.columns)
    for column_index, column in enumerate(table.columns, start=1):
        sheet.cell(row=header_row, column=column_index).value = column
    for offset, row in enumerate(table.rows, start=1):
        for column_index, value in enumerate(row, start=1):
            if column_index > len(table.columns):
                break
            sheet.cell(row=header_row + offset, column=column_index).value = value


def _write_cell_ref(sheet, ref: str, value) -> None:
    try:
        coordinate = coordinate_from_string(ref.replace("$", "").upper())
    except ValueError:
        return
    column_letter, row_number = coordinate
    sheet.cell(row=row_number, column=column_index_from_string(column_letter)).value = value


def _apply_key_values(workbook, payload: FinalPayload) -> None:
    leftover = []
    for item in payload.key_values:
        if not item.target_ref:
            leftover.append(item)
            continue
        sheet_part, _, cell_part = item.target_ref.partition("!")
        sheet = workbook[sheet_part] if sheet_part in workbook.sheetnames else workbook.active
        _write_cell_ref(sheet, cell_part or sheet_part, item.value)
    if leftover:
        sheet = workbook.active
        start = (sheet.max_row or 0) + 2
        sheet.cell(row=start, column=1).value = "Field"
        sheet.cell(row=start, column=2).value = "Value"
        for offset, item in enumerate(leftover, start=1):
            sheet.cell(row=start + offset, column=1).value = item.label
            sheet.cell(row=start + offset, column=2).value = item.value


def render_xlsx(
    *,
    template_path: Path | None,
    template_schema: dict,
    payload: FinalPayload,
    out_path: Path,
) -> Path:
    workbook = None
    if template_path is not None and Path(template_path).exists():
        try:
            workbook = load_workbook(str(template_path))
        except Exception:
            workbook = None

    if workbook is None:
        workbook = Workbook()

    if len(workbook.worksheets) == 1 and not any(
        cell.value is not None for cell in workbook.active[1]
    ):
        target = (
            payload.tables[0].name.split("!")[0].strip() if payload.tables else ""
        ) or "Sheet1"
        workbook.active.title = target[:31]

    if payload.document_title and payload.document_title.strip():
        sheet = workbook.active
        if sheet.cell(row=1, column=1).value is None:
            sheet.cell(row=1, column=1).value = payload.document_title

    for table in payload.tables:
        _write_table(_pick_sheet(workbook, table), table)

    _apply_key_values(workbook, payload)

    out_path = Path(out_path)
    workbook.save(str(out_path))
    return out_path


__all__ = ["render_xlsx"]
