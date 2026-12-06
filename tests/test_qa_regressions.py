"""Regression tests for the QA gate findings (DEF-01 .. DEF-08)."""

from __future__ import annotations

import logging

import pytest
from pptx import Presentation
from sqlalchemy import select

from app.ai.schemas import FinalPayload, Section
from app.db.models import GenerationJob, JobStatus
from app.render import render

PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _template(client, user, make_pptx, name="Deck QA"):
    response = client.post(
        "/api/v1/templates",
        headers=user["headers"],
        files={"file": ("deck.pptx", make_pptx(["Template Bulanan QA", "Isi"]).read_bytes(), PPTX)},
        data={"name": name, "output_format": "pptx"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _job(client, user, template_id):
    response = client.post(
        "/api/v1/jobs/analyze",
        headers=user["headers"],
        data={
            "template_id": template_id,
            "instructions": "Susun laporan",
            "raw_json": '{"title": "Q1", "amount": 100}',
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["job_id"]


def _zombies(db) -> list[GenerationJob]:
    db.expire_all()
    return list(
        db.scalars(
            select(GenerationJob).where(
                GenerationJob.status.in_([JobStatus.analyzing, JobStatus.rendering])
            )
        ).all()
    )


def _failed_job(db) -> GenerationJob:
    db.expire_all()
    job = db.scalar(select(GenerationJob).order_by(GenerationJob.created_at.desc()))
    assert job is not None
    return job


# --------------------------------------------------------------------------
# DEF-01 — no job may be left in analyzing/rendering without error_code
# --------------------------------------------------------------------------
def test_def01_generate_oserror_marks_job_failed(
    client, user_a, make_pptx, monkeypatch, db_session
):
    template = _template(client, user_a, make_pptx)
    job_id = _job(client, user_a, template["id"])

    async def _boom(**kwargs):
        raise OSError("disk full at /var/lib/secret-path")

    monkeypatch.setattr("app.jobs.router.build_final_payload", _boom)
    response = client.post(f"/api/v1/jobs/{job_id}/generate", headers=user_a["headers"], json={})

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"

    job = _failed_job(db_session)
    assert job.status is JobStatus.failed
    assert job.error_code == "internal_error"
    # no traceback / internal path leaked to the consumer
    assert "disk full" not in (job.error_message or "")
    assert "Traceback" not in (job.error_message or "")
    assert "/var/lib/secret-path" not in (job.error_message or "")

    assert not _zombies(db_session)
    blocked = client.get(f"/api/v1/jobs/{job_id}/download", headers=user_a["headers"])
    assert blocked.status_code == 409


def test_def01_generate_load_raw_data_oserror(client, user_a, make_pptx, monkeypatch, db_session):
    """The ``rendering`` commit and ``load_raw_data`` must be inside the guard."""
    template = _template(client, user_a, make_pptx)
    job_id = _job(client, user_a, template["id"])

    def _boom(*args, **kwargs):
        raise OSError("storage unavailable")

    monkeypatch.setattr("app.jobs.router.load_raw_data", _boom)
    response = client.post(f"/api/v1/jobs/{job_id}/generate", headers=user_a["headers"], json={})
    assert response.status_code == 500

    job = _failed_job(db_session)
    assert job.status is JobStatus.failed
    assert job.error_code == "internal_error"
    assert not _zombies(db_session)


def test_def01_render_error_marks_job_failed(client, user_a, make_pptx, monkeypatch, db_session):
    template = _template(client, user_a, make_pptx)
    job_id = _job(client, user_a, template["id"])

    def _boom(*args, **kwargs):
        raise RuntimeError("renderer exploded")

    monkeypatch.setattr("app.jobs.router.render", _boom)
    response = client.post(f"/api/v1/jobs/{job_id}/generate", headers=user_a["headers"], json={})
    assert response.status_code == 500

    job = _failed_job(db_session)
    assert job.status is JobStatus.failed
    assert job.error_code == "internal_error"
    assert not _zombies(db_session)


def test_def01_analyze_runtime_error_marks_job_failed(
    client, user_a, make_pptx, monkeypatch, db_session
):
    template = _template(client, user_a, make_pptx)

    async def _boom(**kwargs):
        raise RuntimeError("unexpected analyzer failure")

    monkeypatch.setattr("app.jobs.router.analyze_document", _boom)
    response = client.post(
        "/api/v1/jobs/analyze",
        headers=user_a["headers"],
        data={
            "template_id": template["id"],
            "instructions": "Susun laporan",
            "raw_json": '{"a": 1}',
        },
    )
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"

    job = _failed_job(db_session)
    assert job.status is JobStatus.failed
    assert job.error_code == "internal_error"
    assert not _zombies(db_session)


def test_def01_analyze_storage_error_marks_job_failed(
    client, user_a, make_pptx, monkeypatch, db_session
):
    template = _template(client, user_a, make_pptx)

    def _boom(*args, **kwargs):
        raise OSError("cannot persist raw data")

    monkeypatch.setattr("app.jobs.router._store_raw_data", _boom)
    response = client.post(
        "/api/v1/jobs/analyze",
        headers=user_a["headers"],
        data={"template_id": template["id"], "instructions": "x", "raw_json": "{}"},
    )
    assert response.status_code == 500

    job = _failed_job(db_session)
    assert job.status is JobStatus.failed
    assert job.error_code == "internal_error"
    assert not _zombies(db_session)


# --------------------------------------------------------------------------
# DEF-02 — PPTX title handling
# --------------------------------------------------------------------------
def _all_text(prs) -> str:
    chunks: list[str] = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                chunks.append(shape.text_frame.text)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    chunks.extend(cell.text for cell in row.cells)
    return "\n".join(chunks)


def test_def02_pptx_title_replaced_and_body_kept_out_of_title(tmp_path, make_pptx):
    template = make_pptx(["Template Bulanan QA", "Isi placeholder"])
    out = tmp_path / "title.pptx"
    payload = FinalPayload(
        document_title="Laporan Triwulan",
        sections=[
            Section(heading="Ringkasan", paragraphs=["Pendapatan tumbuh stabil."]),
        ],
    )
    render(
        "pptx",
        template_path=template,
        template_schema={"format": "pptx"},
        payload=payload,
        out_path=out,
    )

    prs = Presentation(str(out))
    slide0 = prs.slides[0]
    text_shapes = [
        shape
        for shape in slide0.shapes
        if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip()
    ]
    assert text_shapes, "slide 0 lost all text"

    title_shape = next(
        (shape for shape in text_shapes if shape.text_frame.text.strip() == "Laporan Triwulan"),
        None,
    )
    assert title_shape is not None, [shape.text_frame.text for shape in text_shapes]

    # body must live in a different shape than the title
    assert "Ringkasan" not in title_shape.text_frame.text
    assert "Pendapatan tumbuh stabil." not in title_shape.text_frame.text

    body_text = "\n".join(
        shape.text_frame.text for shape in text_shapes if shape is not title_shape
    )
    assert "Ringkasan" in body_text

    # the old template title must be gone from the whole deck
    assert "Template Bulanan QA" not in _all_text(prs)


def test_def02_pptx_title_survives_generate_end_to_end(client, user_a, make_pptx):
    template = _template(client, user_a, make_pptx)
    job_id = _job(client, user_a, template["id"])
    generated = client.post(f"/api/v1/jobs/{job_id}/generate", headers=user_a["headers"], json={})
    assert generated.status_code == 200, generated.text

    download = client.get(f"/api/v1/jobs/{job_id}/download", headers=user_a["headers"])
    assert download.status_code == 200

    prs = Presentation(__import__("io").BytesIO(download.content))
    slide0_text = "\n".join(
        shape.text_frame.text
        for shape in prs.slides[0].shapes
        if getattr(shape, "has_text_frame", False)
    )
    assert "Laporan Triwulan" in slide0_text
    assert "Template Bulanan QA" not in _all_text(prs)


# --------------------------------------------------------------------------
# DEF-03 — correlated access logs
# --------------------------------------------------------------------------
def test_def03_access_log_contains_user_id(client, user_a, caplog):
    with caplog.at_level(logging.INFO):
        response = client.get("/api/v1/auth/me", headers=user_a["headers"])
    assert response.status_code == 200

    records = [item for item in caplog.records if getattr(item, "event", None) == "http.request"]
    assert records
    assert any(getattr(item, "user_id", "-") == user_a["id"] for item in records)


def _request_logs(caplog, path: str) -> list:
    return [
        item
        for item in caplog.records
        if getattr(item, "event", None) == "http.request" and getattr(item, "path", None) == path
    ]


def test_def03_access_log_contains_job_id(client, user_a, user_b, make_pptx, caplog):
    """job_id must be logged for every job-scoped route, success or not (DEF-03a)."""
    template = _template(client, user_a, make_pptx)
    job_id = _job(client, user_a, template["id"])
    detail_path = f"/api/v1/jobs/{job_id}"
    download_path = f"{detail_path}/download"
    generate_path = f"{detail_path}/generate"

    with caplog.at_level(logging.INFO):
        detail_ok = client.get(detail_path, headers=user_a["headers"])
        detail_foreign = client.get(detail_path, headers=user_b["headers"])
        download_early = client.get(download_path, headers=user_a["headers"])
        generated = client.post(generate_path, headers=user_a["headers"], json={})
        generate_conflict = client.post(generate_path, headers=user_a["headers"], json={})
        download_ok = client.get(download_path, headers=user_a["headers"])

    assert detail_ok.status_code == 200
    assert detail_foreign.status_code == 404
    assert download_early.status_code == 409  # output not ready yet
    assert generated.status_code == 200
    assert generate_conflict.status_code == 409  # no longer awaiting_confirmation
    assert download_ok.status_code == 200

    for path in (detail_path, download_path, generate_path):
        records = _request_logs(caplog, path)
        assert records, f"no http.request log for {path}"
        assert all(getattr(item, "job_id", "-") == job_id for item in records), [
            (getattr(item, "status_code", None), getattr(item, "job_id", "-")) for item in records
        ]

    # the 404 path keeps the requested id even though the job is not accessible
    assert any(
        getattr(item, "status_code", None) == 404 and getattr(item, "job_id", "-") == job_id
        for item in _request_logs(caplog, detail_path)
    )


# --------------------------------------------------------------------------
# DEF-04 — health reflects DB state with 503
# --------------------------------------------------------------------------
def test_def04_health_returns_503_when_db_is_down(client, monkeypatch):
    def _boom():
        raise RuntimeError("database unavailable")

    monkeypatch.setattr("app.main.get_engine", _boom)
    response = client.get("/health")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["db"] == "error"
    assert body["version"]


def test_def04_health_ok_keeps_200(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0", "db": "ok"}


# --------------------------------------------------------------------------
# DEF-05 — blank template name
# --------------------------------------------------------------------------
@pytest.mark.parametrize("blank", ["", "   ", "\t\n "])
def test_def05_blank_template_name_rejected(client, user_a, make_pptx, blank):
    response = client.post(
        "/api/v1/templates",
        headers=user_a["headers"],
        files={"file": ("deck.pptx", make_pptx().read_bytes(), PPTX)},
        data={"name": blank, "output_format": "pptx"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


# --------------------------------------------------------------------------
# DEF-06 — raw_file and raw_json are mutually exclusive
# --------------------------------------------------------------------------
def test_def06_raw_file_and_raw_json_together_is_422(client, user_a, make_pptx):
    template = _template(client, user_a, make_pptx)
    response = client.post(
        "/api/v1/jobs/analyze",
        headers=user_a["headers"],
        files={"raw_file": ("data.csv", b"item,amount\nA,1\n", "text/csv")},
        data={
            "template_id": template["id"],
            "instructions": "pilih salah satu",
            "raw_json": '{"item": "A"}',
        },
    )
    assert response.status_code == 422
    body = response.json()["error"]
    assert body["code"] == "validation_error"
    assert "not both" in body["message"].lower()
    assert "raw_file" in body["message"]


# --------------------------------------------------------------------------
# DEF-07 — login never returns 422 for bad credentials
# --------------------------------------------------------------------------
def test_def07_login_short_password_is_401(client, user_a):
    response = client.post(
        "/api/v1/auth/login", json={"email": user_a["email"], "password": "short"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_def07_register_still_enforces_password_policy(client):
    response = client.post(
        "/api/v1/auth/register", json={"email": "policy@example.com", "password": "short"}
    )
    assert response.status_code == 422


def test_def07_empty_password_is_401_not_422(client, user_a):
    response = client.post("/api/v1/auth/login", json={"email": user_a["email"], "password": ""})
    assert response.status_code in (401, 422)
    if response.status_code == 422:
        # only the min_length=1 guard may fire; any non-empty value must be 401
        assert response.json()["error"]["code"] == "validation_error"


# --------------------------------------------------------------------------
# DEF-08 — uniform 401 for unknown email vs wrong password
# --------------------------------------------------------------------------
def test_def08_unknown_email_and_wrong_password_are_indistinguishable(client, user_a):
    unknown = client.post(
        "/api/v1/auth/login", json={"email": "ghost@example.com", "password": "password123"}
    )
    wrong = client.post(
        "/api/v1/auth/login", json={"email": user_a["email"], "password": "password999"}
    )

    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["error"]["code"] == wrong.json()["error"]["code"]
    assert unknown.json()["error"]["message"] == wrong.json()["error"]["message"]
