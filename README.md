# docforge-be

Back-End FastAPI untuk generasi dokumen otomatis (PDF / PPTX / XLSX) dari template milik user +
data mentah, dengan 9Router sebagai gateway AI dan renderer deterministik. Semua resource
diisolasi ketat per `user_id` dari JWT — resource milik user lain selalu dijawab **404**.

## Stack

FastAPI · SQLAlchemy 2.0 · Alembic · Pydantic v2 · PyJWT · httpx · python-pptx · openpyxl ·
ReportLab · pypdf · pytest · ruff · uv

## Prasyarat

- Python ≥ 3.11 (CI & Docker: 3.12)
- [`uv`](https://docs.astral.sh/uv/)
- Tidak butuh library sistem (PDF memakai ReportLab, bukan WeasyPrint)

## Setup

```bash
cp .env.example .env          # isi JWT_SECRET
uv sync --all-groups
make migrate                  # alembic upgrade head
make dev                      # uvicorn --reload di 127.0.0.1:8080
```

## Test

```bash
make test                     # uv run pytest -q
make cov                      # + coverage terminal
make lint                     # ruff check + format --check
```

Test **tidak menyentuh jaringan**: `NINEROUTER_MOCK=true` dipaksa di `tests/conftest.py`,
fixture AI dibaca dari `tests/fixtures/ai/`. 9Router boleh mati total.

Fixture `.pptx/.xlsx/.pdf` dibangkitkan saat test berjalan (tidak ada binary di repo).

## Endpoint

Prefix bisnis: `/api/v1`. Semua endpoint bisnis butuh `Authorization: Bearer <token>`.

| # | Method | Path | Fungsi |
|---|---|---|---|
| 1 | POST | `/api/v1/auth/register` | Daftar, langsung dapat access token |
| 2 | POST | `/api/v1/auth/login` | Login, dapat access token |
| 3 | GET | `/api/v1/auth/me` | Profil user dari token |
| 4 | GET | `/api/v1/preferences/ai` | Preferensi model/suhu + `effective_model` |
| 5 | PUT | `/api/v1/preferences/ai` | Ubah `default_model` / `temperature` (0–2) |
| 6 | POST | `/api/v1/templates` | Upload template (multipart: `file`, `name`, `output_format`) + parse |
| 7 | GET | `/api/v1/templates` | List template milik user (paginated) |
| 8 | GET | `/api/v1/templates/{id}` | Detail + `parsed_schema` |
| 9 | POST | `/api/v1/jobs/analyze` | Analisa sinkron → `awaiting_confirmation` |
| 10 | GET | `/api/v1/jobs` | List job milik user (paginated) |
| 11 | GET | `/api/v1/jobs/{jobId}` | Status + mapping + output |
| 12 | POST | `/api/v1/jobs/{jobId}/generate` | Render → `completed` + output metadata |
| 13 | GET | `/api/v1/jobs/{jobId}/download` | Unduh artefak (hanya `completed`) |
| — | GET | `/health` | Ops: `{status, version, db}` |

### Alur singkat

```bash
BASE=http://127.0.0.1:8080/api/v1

TOKEN=$(curl -s -X POST $BASE/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"me@example.com","password":"password123"}' | jq -r .access_token)
AUTH="Authorization: Bearer $TOKEN"

curl -s $BASE/templates -H "$AUTH" \
  -F "file=@template.xlsx" -F "name=Laporan Bulanan" -F "output_format=xlsx"

curl -s -X POST $BASE/jobs/analyze -H "$AUTH" \
  -F "template_id=<id>" -F "instructions=Susun laporan dari data ini" \
  -F 'raw_json=[{"item":"A","amount":100}]'

curl -s -X POST $BASE/jobs/<jobId>/generate -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"answers":{"q1":"DD/MM/YYYY"}}'

curl -s -OJ $BASE/jobs/<jobId>/download -H "$AUTH"
```

### Error envelope

```json
{"error": {"code": "not_found", "message": "Job not found", "request_id": "..."}}
```

Kode: `unauthenticated`, `forbidden`, `not_found`, `validation_error`, `payload_too_large`,
`unsupported_media_type`, `conflict`, `ai_unavailable`, `ai_invalid_output`, `render_failed`.

## Struktur

```
app/
  main.py          wiring: CORS, request_id middleware, error envelope, /health
  core/            config, security (scrypt+JWT), logging JSON, errors, deps
  db/              base, session, models (4 tabel)
  auth/            register/login/me
  preferences/     preferensi model AI per user
  templates/       upload + parser pdf/pptx/xlsx + schema summary
  jobs/            router + state machine (satu-satunya tempat transisi status)
  ai/              NineRouterClient (retry+repair loop), prompts, schema output
  render/          registry + pdf/pptx/xlsx renderer
  storage/         safe_path (anti traversal), save_upload, checksum, schema_store
  api/v1/          agregasi router
migrations/        alembic (0001_initial)
tests/             89 test, fixture dokumen dibangkitkan runtime
```

## Storage layout

```
STORAGE_ROOT/{user_id}/templates/{template_id}/{filename}
STORAGE_ROOT/{user_id}/outputs/{job_id}/{filename}
STORAGE_ROOT/{user_id}/raw/{job_id}/{filename}
```

Semua path dibangun lewat satu fungsi `safe_path()` yang me-resolve `realpath` lalu memastikan
hasilnya tetap di dalam root user. Path yang disimpan di DB selalu relatif terhadap
`STORAGE_ROOT`.

## Keputusan desain

1. **Status kanonik `rendering`.** Spesifikasi sempat menyebut `mapping_and_rendering`, tetapi
   nilai enum yang dipakai adalah `rendering`:
   `draft → analyzing → awaiting_confirmation → rendering → completed | failed`,
   plus `cancelled` dari `awaiting_confirmation`. Transisi ilegal → 409 (`app/jobs/state.py`).
2. **PDF memakai ReportLab**, bukan WeasyPrint, karena WeasyPrint butuh pango/cairo yang tidak
   tersedia di VPS ini. Tidak ada dependency sistem tambahan.
3. **Password hashing memakai stdlib `hashlib.scrypt`** (format `scrypt$n$r$p$salt$hash`),
   bukan passlib/bcrypt — menghindari risiko wheel native di Python 3.14.
4. **Anti-enumeration: resource milik user lain → 404**, bukan 403. 401 hanya untuk token
   tidak ada/invalid/expired. `user_id` selalu diambil dari klaim JWT `sub`, tidak pernah dari
   body/query.
5. **`POST /jobs/analyze` sinkron** (tanpa worker/queue di v1); progres dibaca via polling
   `GET /jobs/{jobId}`.
6. **AI output divalidasi ketat** oleh Pydantic (`FinalPayload` menolak payload kosong) dengan
   repair loop maksimum 3 panggilan, lalu `ai_invalid_output`.

## Docker

```bash
make docker-build
docker compose up -d --build     # port 8080, non-root user, healthcheck /health
```

## Migrasi

```bash
make migrate                                  # upgrade head
make revision m="tambah kolom x"              # autogenerate
```
