"""Cross-user isolation: another user's resource must be 404 everywhere."""

from __future__ import annotations


def _analyze(client, user, template_id, raw_json='{"title": "Q1", "amount": 10}'):
    return client.post(
        "/api/v1/jobs/analyze",
        headers=user["headers"],
        data={
            "template_id": template_id,
            "instructions": "Buat laporan triwulan",
            "raw_json": raw_json,
        },
    )


def _pipeline(client, user, make_pptx):
    template = client.post(
        "/api/v1/templates",
        headers=user["headers"],
        files={
            "file": (
                "tpl.pptx",
                make_pptx(["Deck"]).read_bytes(),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
        data={"name": "Deck", "output_format": "pptx"},
    ).json()
    job = _analyze(client, user, template["id"]).json()
    return template, job


def test_other_users_template_is_404(client, user_a, user_b, make_pptx):
    template, _ = _pipeline(client, user_a, make_pptx)

    assert (
        client.get(f"/api/v1/templates/{template['id']}", headers=user_b["headers"]).status_code
        == 404
    )


def test_other_users_job_is_404(client, user_a, user_b, make_pptx):
    _, job = _pipeline(client, user_a, make_pptx)

    assert client.get(f"/api/v1/jobs/{job['job_id']}", headers=user_b["headers"]).status_code == 404


def test_other_users_download_is_404(client, user_a, user_b, make_pptx):
    _, job = _pipeline(client, user_a, make_pptx)
    client.post(f"/api/v1/jobs/{job['job_id']}/generate", headers=user_a["headers"], json={})

    response = client.get(f"/api/v1/jobs/{job['job_id']}/download", headers=user_b["headers"])
    assert response.status_code == 404


def test_other_users_generate_is_404(client, user_a, user_b, make_pptx):
    _, job = _pipeline(client, user_a, make_pptx)

    response = client.post(
        f"/api/v1/jobs/{job['job_id']}/generate", headers=user_b["headers"], json={}
    )
    assert response.status_code == 404


def test_cannot_analyze_with_foreign_template(client, user_a, user_b, make_pptx):
    template, _ = _pipeline(client, user_a, make_pptx)

    response = _analyze(client, user_b, template["id"])
    assert response.status_code == 404


def test_listings_are_scoped(client, user_a, user_b, make_pptx):
    _pipeline(client, user_a, make_pptx)

    assert client.get("/api/v1/templates", headers=user_a["headers"]).json()["total"] == 1
    assert client.get("/api/v1/templates", headers=user_b["headers"]).json()["total"] == 0
    assert client.get("/api/v1/jobs", headers=user_a["headers"]).json()["total"] == 1
    assert client.get("/api/v1/jobs", headers=user_b["headers"]).json()["total"] == 0


def test_all_business_endpoints_require_auth(client):
    calls = [
        client.get("/api/v1/templates"),
        client.get("/api/v1/templates/anything"),
        client.get("/api/v1/jobs"),
        client.get("/api/v1/jobs/anything"),
        client.get("/api/v1/jobs/anything/download"),
        client.get("/api/v1/preferences/ai"),
        client.put("/api/v1/preferences/ai", json={"temperature": 0.5}),
        client.post("/api/v1/jobs/anything/generate", json={}),
    ]
    assert [call.status_code for call in calls] == [401] * len(calls)


def test_preferences_isolated(client, user_a, user_b):
    client.put(
        "/api/v1/preferences/ai",
        headers=user_a["headers"],
        json={"default_model": "gpt-custom", "temperature": 1.1},
    )
    mine = client.get("/api/v1/preferences/ai", headers=user_a["headers"]).json()
    theirs = client.get("/api/v1/preferences/ai", headers=user_b["headers"]).json()

    assert mine["default_model"] == "gpt-custom"
    assert mine["is_default"] is False
    assert theirs["default_model"] is None
    assert theirs["is_default"] is True
