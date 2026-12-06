"""Job lifecycle: analyze -> generate -> download, plus the state machine."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.ai.orchestrator import analyze_document as real_analyze_document
from app.core.errors import AiUnavailableError, ConflictError
from app.db.models import GenerationJob, JobStatus
from app.jobs.state import transition

PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


def _template(client, user, make_pptx):
    response = client.post(
        "/api/v1/templates",
        headers=user["headers"],
        files={"file": ("deck.pptx", make_pptx(["Deck", "{{body}}"]).read_bytes(), PPTX)},
        data={"name": "Deck Triwulan", "output_format": "pptx"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _analyze(client, user, template_id, raw_json='{"title": "Q1", "amount": 125000}'):
    return client.post(
        "/api/v1/jobs/analyze",
        headers=user["headers"],
        data={
            "template_id": template_id,
            "instructions": "Susun laporan triwulan dari data ini",
            "raw_json": raw_json,
        },
    )


def test_analyze_returns_awaiting_confirmation(client, user_a, make_pptx):
    template = _template(client, user_a, make_pptx)
    response = _analyze(client, user_a, template["id"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "awaiting_confirmation"
    assert isinstance(body["proposed_mapping"], list) and body["proposed_mapping"]
    assert body["ai_model_used"]


def test_analyze_with_raw_file_csv(client, user_a, make_pptx):
    template = _template(client, user_a, make_pptx)
    response = client.post(
        "/api/v1/jobs/analyze",
        headers=user_a["headers"],
        files={"raw_file": ("data.csv", b"item,amount\nA,10\nB,20\n", "text/csv")},
        data={"template_id": template["id"], "instructions": "Pakai CSV ini"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "awaiting_confirmation"


def test_analyze_requires_raw_data(client, user_a, make_pptx):
    template = _template(client, user_a, make_pptx)
    response = client.post(
        "/api/v1/jobs/analyze",
        headers=user_a["headers"],
        data={"template_id": template["id"], "instructions": "tanpa data"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_analyze_unknown_template_is_404(client, user_a):
    response = _analyze(client, user_a, "missing-template-id")
    assert response.status_code == 404


def test_generate_completes_and_download_works(client, user_a, make_pptx):
    template = _template(client, user_a, make_pptx)
    job = _analyze(client, user_a, template["id"]).json()
    job_id = job["job_id"]

    generated = client.post(
        f"/api/v1/jobs/{job_id}/generate",
        headers=user_a["headers"],
        json={"answers": {"q1": "DD/MM/YYYY"}},
    )
    assert generated.status_code == 200, generated.text
    body = generated.json()
    assert body["status"] == "completed"
    output = body["output"]
    assert output["file_name"].endswith(".pptx")
    assert len(output["sha256"]) == 64
    assert output["size_bytes"] > 0
    assert output["download_url"] == f"/api/v1/jobs/{job_id}/download"

    download = client.get(output["download_url"], headers=user_a["headers"])
    assert download.status_code == 200
    assert download.headers["content-type"] == PPTX
    assert "attachment" in download.headers["content-disposition"]
    assert download.content.startswith(b"PK\x03\x04")

    detail = client.get(f"/api/v1/jobs/{job_id}", headers=user_a["headers"]).json()
    assert detail["status"] == "completed"
    assert detail["error"] is None
    assert detail["output"]["sha256"] == output["sha256"]


def test_download_before_completion_is_409(client, user_a, make_pptx):
    template = _template(client, user_a, make_pptx)
    job_id = _analyze(client, user_a, template["id"]).json()["job_id"]

    response = client.get(f"/api/v1/jobs/{job_id}/download", headers=user_a["headers"])
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


def test_generate_twice_is_conflict(client, user_a, make_pptx):
    template = _template(client, user_a, make_pptx)
    job_id = _analyze(client, user_a, template["id"]).json()["job_id"]
    assert (
        client.post(
            f"/api/v1/jobs/{job_id}/generate", headers=user_a["headers"], json={}
        ).status_code
        == 200
    )
    second = client.post(f"/api/v1/jobs/{job_id}/generate", headers=user_a["headers"], json={})
    assert second.status_code == 409


def test_generate_xlsx_and_pdf_formats(client, user_a, make_xlsx, make_pdf):
    for maker, fmt in (
        (make_xlsx, "xlsx"),
        (make_pdf, "pdf"),
    ):
        path = maker()
        content_types = {
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "pdf": "application/pdf",
        }
        template = client.post(
            "/api/v1/templates",
            headers=user_a["headers"],
            files={"file": (path.name, path.read_bytes(), content_types[fmt])},
            data={"name": f"Tpl {fmt}", "output_format": fmt},
        )
        assert template.status_code == 201, template.text
        job = _analyze(client, user_a, template.json()["id"]).json()
        generated = client.post(
            f"/api/v1/jobs/{job['job_id']}/generate", headers=user_a["headers"], json={}
        )
        assert generated.status_code == 200, generated.text
        download = client.get(f"/api/v1/jobs/{job['job_id']}/download", headers=user_a["headers"])
        assert download.status_code == 200
        assert len(download.content) > 0


def test_illegal_transition_rejected():
    job = GenerationJob(user_id="u", template_id="t", status=JobStatus.draft)
    with pytest.raises(ConflictError):
        transition(job, JobStatus.completed)
    assert job.status is JobStatus.draft

    job.status = JobStatus.completed
    with pytest.raises(ConflictError):
        transition(job, JobStatus.rendering)


def test_transition_to_failed_records_error():
    job = GenerationJob(user_id="u", template_id="t", status=JobStatus.analyzing)
    transition(job, JobStatus.failed, error_code="ai_unavailable", error_message="gateway down")
    assert job.status is JobStatus.failed
    assert job.error_code == "ai_unavailable"
    assert job.error_message == "gateway down"


def test_ai_failure_marks_job_failed(client, user_a, make_pptx, monkeypatch, db_session):
    template = _template(client, user_a, make_pptx)

    async def _boom(**kwargs):
        raise AiUnavailableError("9Router is down")

    monkeypatch.setattr("app.jobs.router.analyze_document", _boom)
    response = _analyze(client, user_a, template["id"])
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "ai_unavailable"

    db_session.expire_all()
    job = db_session.scalar(select(GenerationJob).order_by(GenerationJob.created_at.desc()))
    assert job is not None
    assert job.status is JobStatus.failed
    assert job.error_code == "ai_unavailable"


def test_ai_failure_during_generate_marks_failed(
    client, user_a, make_pptx, monkeypatch, db_session
):
    template = _template(client, user_a, make_pptx)
    job_id = _analyze(client, user_a, template["id"]).json()["job_id"]

    async def _boom(**kwargs):
        raise AiUnavailableError("9Router is down")

    monkeypatch.setattr("app.jobs.router.build_final_payload", _boom)
    response = client.post(f"/api/v1/jobs/{job_id}/generate", headers=user_a["headers"], json={})
    assert response.status_code == 502

    db_session.expire_all()
    detail = client.get(f"/api/v1/jobs/{job_id}", headers=user_a["headers"]).json()
    assert detail["status"] == "failed"
    assert detail["error"]["code"] == "ai_unavailable"


def test_list_jobs_pagination(client, user_a, make_pptx):
    template = _template(client, user_a, make_pptx)
    for index in range(3):
        assert (
            _analyze(client, user_a, template["id"], json.dumps({"title": f"Q{index}"})).status_code
            == 201
        )

    page = client.get(
        "/api/v1/jobs", headers=user_a["headers"], params={"page": 1, "page_size": 2}
    ).json()
    assert page["total"] == 3
    assert len(page["items"]) == 2
    assert page["items"][0]["template_id"] == template["id"]


def test_analyze_uses_ai_mock_not_network(client, user_a, make_pptx):
    """Guard: the mock path never needs a reachable 9Router."""
    assert real_analyze_document is not None
    template = _template(client, user_a, make_pptx)
    assert _analyze(client, user_a, template["id"]).status_code == 201
