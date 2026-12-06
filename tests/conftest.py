"""Shared pytest fixtures.

Environment is configured *before* any ``app.*`` import so the settings
singleton picks up the test values. No test may touch the network:
``NINEROUTER_MOCK=true`` is always set here.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path

_TMP_ROOT = Path(tempfile.mkdtemp(prefix="docforge-test-"))
FIXTURES_DIR = Path(__file__).parent / "fixtures"

os.environ["APP_ENV"] = "test"
os.environ["JWT_SECRET"] = "test-secret-key-with-at-least-32-bytes!!"
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_ROOT}/docforge-test.db"
os.environ["STORAGE_ROOT"] = str(_TMP_ROOT / "storage")
os.environ["NINEROUTER_MOCK"] = "true"
os.environ["NINEROUTER_MOCK_FIXTURES_DIR"] = str(FIXTURES_DIR / "ai")
os.environ["NINEROUTER_BASE_URL"] = "http://127.0.0.1:9"  # deliberately unreachable
os.environ["CORS_ALLOWED_ORIGINS"] = "http://localhost:3000"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.session import create_all, get_engine, get_sessionmaker, reset_engine  # noqa: E402


@pytest.fixture(scope="session")
def tmp_root() -> Path:
    return _TMP_ROOT


@pytest.fixture(autouse=True)
def _fresh_database(tmp_path: Path):
    """Every test gets its own sqlite file and empty storage tree."""
    db_file = tmp_path / f"db-{uuid.uuid4().hex}.sqlite"
    reset_engine(f"sqlite:///{db_file}")
    settings.storage_root = str(tmp_path / "storage")
    Path(settings.storage_root).mkdir(parents=True, exist_ok=True)
    create_all()
    yield
    get_engine().dispose()


@pytest.fixture
def db_session(_fresh_database) -> Session:
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def app():
    from app.main import app as fastapi_app

    return fastapi_app


@pytest.fixture
def client(app, _fresh_database):
    # raise_server_exceptions=False so 500 paths (DEF-01) are observable as responses
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def _register(client: TestClient, email: str | None = None, password: str = "password123") -> dict:
    email = email or f"user-{uuid.uuid4().hex[:10]}@example.com"
    response = client.post("/api/v1/auth/register", json={"email": email, "password": password})
    assert response.status_code == 201, response.text
    body = response.json()
    token = (
        body.get("access_token")
        or client.post("/api/v1/auth/login", json={"email": email, "password": password}).json()[
            "access_token"
        ]
    )
    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200, me.text
    return {
        "id": me.json()["id"],
        "email": email,
        "password": password,
        "token": token,
        "headers": headers,
    }


@pytest.fixture
def register_user(client):
    def _factory(email: str | None = None, password: str = "password123") -> dict:
        return _register(client, email=email, password=password)

    return _factory


@pytest.fixture
def user_a(register_user) -> dict:
    return register_user("alice@example.com")


@pytest.fixture
def user_b(register_user) -> dict:
    return register_user("bob@example.com")


@pytest.fixture
def auth_headers_a(user_a) -> dict:
    return user_a["headers"]


@pytest.fixture
def auth_headers_b(user_b) -> dict:
    return user_b["headers"]


# --------------------------------------------------------------------------
# Document builders — fixtures are generated, never committed as binaries.
# --------------------------------------------------------------------------


def build_pptx(path: Path, texts: list[str] | None = None) -> Path:
    from pptx import Presentation
    from pptx.util import Inches

    texts = texts or ["Quarterly Report", "Replace me: {{body}}"]
    prs = Presentation()
    blank = prs.slide_layouts[6]
    for index, text in enumerate(texts):
        slide = prs.slides.add_slide(blank)
        box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(2))
        box.text_frame.text = text
        frame = slide.shapes.add_textbox(Inches(1), Inches(4), Inches(8), Inches(1))
        frame.text_frame.text = f"Slide {index + 1}"
    path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(path))
    return path


def build_xlsx(
    path: Path,
    headers: list[str] | None = None,
    rows: list[list] | None = None,
    sheet_name: str = "Sheet1",
) -> Path:
    from openpyxl import Workbook

    headers = headers or ["Item", "Amount"]
    rows = rows or [["A", 100], ["B", 200]]
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name
    ws.append(headers)
    for row in rows:
        ws.append(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))
    return path


def build_pdf(path: Path, texts: list[str] | None = None) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    texts = texts or ["Template PDF", "Isi placeholder {{body}}"]
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = canvas.Canvas(str(path), pagesize=A4)
    height = A4[1] - 72
    for line in texts:
        doc.drawString(72, height, line)
        height -= 20
    doc.showPage()
    doc.save()
    return path


@pytest.fixture
def make_pptx(tmp_path):
    def _make(texts: list[str] | None = None, name: str = "template.pptx") -> Path:
        return build_pptx(tmp_path / name, texts)

    return _make


@pytest.fixture
def make_xlsx(tmp_path):
    def _make(headers=None, rows=None, name: str = "template.xlsx") -> Path:
        return build_xlsx(tmp_path / name, headers, rows)

    return _make


@pytest.fixture
def make_pdf(tmp_path):
    def _make(texts: list[str] | None = None, name: str = "template.pdf") -> Path:
        return build_pdf(tmp_path / name, texts)

    return _make


@pytest.fixture
def sample_files(make_pptx, make_xlsx, make_pdf) -> dict[str, Path]:
    return {
        "pptx": make_pptx(["Deck", "{{body}}"]),
        "xlsx": make_xlsx(),
        "pdf": make_pdf(),
    }


@pytest.fixture
def upload_template(client):
    """Upload a generated template and return the parsed JSON body."""

    def _upload(user: dict, path: Path, output_format: str | None = None, name: str = "tpl"):
        ext = path.suffix.lstrip(".")
        content_types = {
            "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "pdf": "application/pdf",
        }
        with open(path, "rb") as handle:
            response = client.post(
                "/api/v1/templates",
                headers=user["headers"],
                files={
                    "file": (path.name, handle, content_types.get(ext, "application/octet-stream"))
                },
                data={"name": name, "output_format": output_format or ext},
            )
        assert response.status_code == 201, response.text
        return response.json()

    return _upload
