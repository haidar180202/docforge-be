# DocForge Back-End (`docforge-be`)

Layanan **Back-End** FastAPI untuk aplikasi pembuatan dokumen otomatis (`PDF`, `PPTX`, `XLSX`) berbasis template dan data mentah, diorkestrasi oleh AI (9Router / Gemini Flash / Mock Mode) dengan isolasi data ketat per `user_id`.

---

## 1. Fitur Utama
- **Layered Architecture**: Terpisah jelas antara `auth`, `templates`, `jobs`, `ai`, `render`, `storage`, dan `db`.
- **Isolasi Data Per User**: Setiap query dan operasi path file di-scoping ke `user_id` yang sah (akses resource user lain mengembalikan `404` anti-enumeration).
- **Two-Phase Generation**:
  - **Tahap 1 (Analyze)**: AI mengekstrak skema template dan data mentah, lalu mengusulkan mapping & pertanyaan klarifikasi (`awaiting_confirmation`).
  - **Tahap 2 (Generate)**: Menerima koreksi/jawaban klarifikasi, menyusun payload tervalidasi skema ketat Pydantic (`FinalPayload`), dan merender file secara deterministik.
- **3 Renderer Deterministik**:
  - **XLSX**: `openpyxl` (mempertahankan style & formula, mengisi cell ref target).
  - **PPTX**: `python-pptx` (template-preserving, mengganti placeholder judul & mengisi tabel).
  - **PDF**: `ReportLab` platypus (layout terstruktur, header/footer, siap diekstrak via `pypdf`).
- **Smart Hybrid AI Client**: Mendukung 9Router lokal (`http://localhost:20128/v1`) dengan model `ag/gemini-3-flash`, lengkap dengan *retry/backoff* dan *smart mock fallback* otomatis jika gateway offline.

---

## 2. Daftar Endpoint REST API (`/api/v1`)

| Method | Endpoint | Deskripsi | Auth |
|---|---|---|---|
| POST | `/api/v1/auth/register` | Pendaftaran akun user baru | Public |
| POST | `/api/v1/auth/login` | Login & penerbitan token akses JWT | Public |
| GET | `/api/v1/auth/me` | Detail profil user yang sedang login | Bearer Token |
| GET | `/api/v1/preferences/ai` | Baca preferensi AI user | Bearer Token |
| PUT | `/api/v1/preferences/ai` | Ubah preferensi model/suhu AI user | Bearer Token |
| POST | `/api/v1/templates` | Upload template (`pdf`, `pptx`, `xlsx`) & parsing skema | Bearer Token |
| GET | `/api/v1/templates` | Daftar seluruh template milik user | Bearer Token |
| GET | `/api/v1/templates/{id}` | Detail template & parsed schema | Bearer Token |
| POST | `/api/v1/jobs/analyze` | Buat job baru & jalankan Tahap 1 (Analisis AI) | Bearer Token |
| POST | `/api/v1/jobs/{jobId}/generate` | Jalankan Tahap 2 (Render Dokumen Final) | Bearer Token |
| GET | `/api/v1/jobs` | Daftar riwayat job generasi dokumen | Bearer Token |
| GET | `/api/v1/jobs/{jobId}` | Cek status terkini, pertanyaan, & metadata job | Bearer Token |
| GET | `/api/v1/jobs/{jobId}/download` | Unduh file hasil render (`Content-Disposition: attachment`) | Bearer Token |
| GET | `/health` | Cek status kesehatan server & database | Public |

---

## 3. Cara Menjalankan (Development)

### A. Setup Environment
```bash
cd docforge-be
python3 -m venv .venv
source .venv/bin/activate
pip install uv
uv sync
```

### B. Konfigurasi `.env`
Salin dari `.env.example` ke `.env`:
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

### C. Menjalankan Server Uvicorn
```bash
.venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8080
```
- **Swagger UI**: `http://localhost:8080/docs`
- **ReDoc**: `http://localhost:8080/redoc`

---

## 4. Menjalankan Test Suite (Pytest)
```bash
.venv/bin/python -m pytest -q
```
*(Total 108 test case mencakup isolasi user, path traversal guard, auth, renderers, dan ai orchestrator dengan coverage 92%).*
