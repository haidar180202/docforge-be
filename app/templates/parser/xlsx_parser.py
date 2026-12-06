"""Parse an uploaded XLSX template into a JSON-serialisable schema."""

from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook

from app.core.errors import UnsupportedMediaTypeError


def parse_xlsx(path: Path) -> dict:
    try:
        workbook = load_workbook(str(path), data_only=False)
    except Exception as exc:  # noqa: BLE001 - openpyxl raises many types
        raise UnsupportedMediaTypeError("File is not a readable .xlsx document") from exc

    sheets: list[dict] = []
    for sheet in workbook.worksheets:
        max_row = sheet.max_row or 0
        max_column = sheet.max_column or 0
        headers: list[str] = []
        if max_row and max_column:
            headers = [
                "" if cell.value is None else str(cell.value).strip()
                for cell in sheet[1][:max_column]
            ]
        sample_rows: list[list] = []
        for row in sheet.iter_rows(min_row=2, max_row=min(max_row, 6), max_col=max_column):
            sample_rows.append([cell.value for cell in row])
        formulas = [
            {"cell": cell.coordinate, "formula": cell.value}
            for row in sheet.iter_rows()
            for cell in row
            if isinstance(cell.value, str) and cell.value.startswith("=")
        ]
        sheets.append(
            {
                "name": sheet.title,
                "max_row": max_row,
                "max_column": max_column,
                "headers": [header for header in headers if header],
                "sample_rows": sample_rows,
                "formulas": formulas,
            }
        )

    return {
        "format": "xlsx",
        "sheet_names": [sheet["name"] for sheet in sheets],
        "sheets": sheets,
        "required_fields": sorted({header for sheet in sheets for header in sheet["headers"]}),
    }


__all__ = ["parse_xlsx"]
