# DocForge Back-End (`docforge-be`)

A FastAPI **Back-End** service for automated document generation (`PDF`, `PPTX`, `XLSX`) based on templates and raw data, orchestrated by AI (9Router / Gemini Flash / Mock Mode) with strict data isolation per `user_id`.

---

## 1. Key Features
- **Layered Architecture**: Clean separation of concerns across `auth`, `templates`, `jobs`, `ai`, `render`, `storage`, and `db`.
- **Per-User Data Isolation**: Every database query and file path operation is scoped to an authenticated `user_id` (accessing another user's resources returns `404` for anti-enumeration protection).
- **Two-Phase Generation**:
  - **Phase 1 (Analyze)**: AI extracts the template schema and raw data, then proposes field mappings and clarification questions (`awaiting_confirmation`).
  - **Phase 2 (Generate)**: Accepts user corrections or clarification answers, constructs a strictly validated Pydantic payload (`FinalPayload`), and deterministically renders the output file.
- **3 Deterministic Renderers**:
  - **XLSX**: `openpyxl` (preserves styles & formulas, populates target cell references).
  - **PPTX**: `python-pptx` (template-preserving, replaces title placeholders & populates tables).
  - **PDF**: `ReportLab` platypus (structured layout, headers/footers, ready for text extraction via `pypdf`).
- **Smart Hybrid AI Client**: Supports local 9Router (`http://localhost:20128/v1`) with the `ag/gemini-3-flash` model, complete with *retry/backoff* mechanisms and automatic *smart mock fallback* if the gateway is offline.

---

## 2. REST API Endpoints (`/api/v1`)

| Method | Endpoint | Description | Auth |
|---|---|---|---|
| POST | `/api/v1/auth/register` | Register a new user account | Public |
| POST | `/api/v1/auth/login` | Authenticate user & issue JWT access token | Public |
| GET | `/api/v1/auth/me` | Retrieve profile details of the logged-in user | Bearer Token |
| GET | `/api/v1/preferences/ai` | Retrieve user's AI preferences | Bearer Token |
| PUT | `/api/v1/preferences/ai` | Update user's AI model/temperature preferences | Bearer Token |
| POST | `/api/v1/templates` | Upload template (`pdf`, `pptx`, `xlsx`) & parse schema | Bearer Token |
| GET | `/api/v1/templates` | List all templates owned by the user | Bearer Token |
| GET | `/api/v1/templates/{id}` | Retrieve template details & parsed schema | Bearer Token |
| POST | `/api/v1/jobs/analyze` | Create a new job & execute Phase 1 (AI Analysis) | Bearer Token |
| POST | `/api/v1/jobs/{jobId}/generate` | Execute Phase 2 (Render Final Document) | Bearer Token |
| GET | `/api/v1/jobs` | List document generation job history | Bearer Token |
| GET | `/api/v1/jobs/{jobId}` | Check current job status, questions, & metadata | Bearer Token |
| GET | `/api/v1/jobs/{jobId}/download` | Download rendered output file (`Content-Disposition: attachment`) | Bearer Token |
| GET | `/health` | Check server & database health status | Public |

---

## 3. Getting Started (Development)

### A. Environment Setup
```bash
cd docforge-be
python3 -m venv .venv
source .venv/bin/activate
pip install uv
uv sync
```

### B. `.env` Configuration
Copy `.env.example` to `.env`:
```env
PORT=8080
APP_ENV=dev
DATABASE_URL=sqlite:///./docforge.db
JWT_SECRET=production-secret-key-change-me
STORAGE_ROOT=./var/storage
NINEROUTER_BASE_URL=http://localhost:20128/v1
NINEROUTER_API_KEY=sk-ef2ae9a1499b7f6e-0g1dur-aebe1d23
NINEROUTER_DEFAULT_MODEL=ag/gemini-3-flash
NINEROUTER_MOCK=false
CORS_ALLOWED_ORIGINS=http://localhost:3000,http://localhost:3001
```

### C. Running the Uvicorn Server
```bash
.venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8080
```
- **Swagger UI**: `http://localhost:8080/docs`
- **ReDoc**: `http://localhost:8080/redoc`

---

## 4. Running the Test Suite (Pytest)
```bash
.venv/bin/python -m pytest -q
```
*(A total of 108 test cases covering user isolation, path traversal guards, authentication, renderers, and the AI orchestrator with 92% code coverage.)*
