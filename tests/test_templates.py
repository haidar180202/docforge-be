"""Template upload: parsing, validation, listing."""

from __future__ import annotations

import io
from pathlib import Path

from app.core.config import settings

CONTENT_TYPES = {
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}


def _upload(client, user, path, output_format=None, name="Template"):
    with open(path, "rb") as handle:
        return client.post(
            "/api/v1/templates",
            headers=user["headers"],
            files={"file": (path.name, handle, CONTENT_TYPES[path.suffix.lstrip(".")])},
            data={"name": name, "output_format": output_format or path.suffix.lstrip(".")},
        )


def test_upload_pptx_parses_schema(client, user_a, make_pptx):
    path = make_pptx(["Judul Deck", "Isi {{body}}"])
    response = _upload(client, user_a, path, name="Deck Q1")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["output_format"] == "pptx"
    assert body["schema_summary"]["slide_count"] == 2
    assert body["schema_summary"]["text_count"] >= 2
    assert body["size_bytes"] > 0

    detail = client.get(f"/api/v1/templates/{body['id']}", headers=user_a["headers"])
    assert detail.status_code == 200
    assert detail.json()["parsed_schema"]["format"] == "pptx"


def test_upload_xlsx_exposes_headers(client, user_a, make_xlsx):
    path = make_xlsx(headers=["Item", "Amount"], rows=[["A", 10]])
    response = _upload(client, user_a, path)
    assert response.status_code == 201, response.text
    summary = response.json()["schema_summary"]
    assert summary["format"] == "xlsx"
    assert "Item" in summary["columns"]


def test_upload_pdf_counts_pages(client, user_a, make_pdf):
    path = make_pdf(["Laporan", "Isi"])
    response = _upload(client, user_a, path)
    assert response.status_code == 201, response.text
    assert response.json()["schema_summary"]["page_count"] >= 1


def test_upload_rejects_unknown_extension(client, user_a):
    response = client.post(
        "/api/v1/templates",
        headers=user_a["headers"],
        files={"file": ("evil.exe", io.BytesIO(b"MZ\x90\x00"), "application/octet-stream")},
        data={"name": "evil", "output_format": "pdf"},
    )
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_upload_rejects_extension_format_mismatch(client, user_a, make_pdf):
    path = make_pdf()
    response = _upload(client, user_a, path, output_format="xlsx")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_upload_rejects_invalid_output_format(client, user_a, make_pptx):
    path = make_pptx()
    response = _upload(client, user_a, path, output_format="docx")
    assert response.status_code == 422


def test_upload_rejects_bad_magic_bytes(client, user_a):
    response = client.post(
        "/api/v1/templates",
        headers=user_a["headers"],
        files={
            "file": ("fake.pdf", io.BytesIO(b"this is definitely not a pdf"), "application/pdf")
        },
        data={"name": "fake", "output_format": "pdf"},
    )
    assert response.status_code == 415


def test_upload_rejects_oversized_file(client, user_a, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_bytes", 1024)
    payload = b"PK\x03\x04" + b"0" * 5000
    response = client.post(
        "/api/v1/templates",
        headers=user_a["headers"],
        files={"file": ("big.pptx", io.BytesIO(payload), CONTENT_TYPES["pptx"])},
        data={"name": "big", "output_format": "pptx"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_upload_requires_auth(client, make_pptx):
    path = make_pptx()
    with open(path, "rb") as handle:
        response = client.post(
            "/api/v1/templates",
            files={"file": (path.name, handle, CONTENT_TYPES["pptx"])},
            data={"name": "x", "output_format": "pptx"},
        )
    assert response.status_code == 401


def test_list_templates_only_returns_own(client, user_a, user_b, make_pptx):
    assert _upload(client, user_a, make_pptx()).status_code == 201
    mine = client.get("/api/v1/templates", headers=user_a["headers"]).json()
    assert mine["total"] == 1
    theirs = client.get("/api/v1/templates", headers=user_b["headers"]).json()
    assert theirs["total"] == 0
    assert theirs["items"] == []


def test_get_unknown_template_is_404(client, user_a):
    response = client.get("/api/v1/templates/does-not-exist", headers=user_a["headers"])
    assert response.status_code == 404


def test_storage_layout_is_per_user(client, user_a, make_pptx):
    body = _upload(client, user_a, make_pptx()).json()
    expected = Path(settings.storage_root) / user_a["id"] / "templates" / body["id"]
    assert expected.is_dir()
    assert any(expected.iterdir())
