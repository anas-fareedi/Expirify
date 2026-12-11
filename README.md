# 🏷️ Expirify Backend API
url -  https://expirify.onrender.com
### start server
.\.venv\Scripts\python.exe -m uvicorn APP.main:app --reload --host 127.0.0.1 --port 8000

[![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-009688.svg?style=flat&logo=FastAPI&logoColor=white)](https://fastapi.tiangolo.com)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Supabase-336791.svg?style=flat&logo=postgresql&logoColor=white)](https://supabase.com)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

**Expirify** is a high-performance, robust REST backend API for smart barcode/QR code expiry tracking and food/medicine inventory management. It combines Gemini Multimodal AI for label OCR and shelf-life estimation, Open Food Facts barcode lookup, ZXing-JS client-side barcode/QR scanning, Supabase integration, and scheduled expiry notifications.

---

## ✨ Features & Capabilities

- 🔐 **Dual Auth System**: Standalone JWT auth (email & phone signup/login) **plus** Supabase JWT validation for frontend integration with Lovable/React apps.
- 📷 **Image OCR Scanning**: Upload product label photos → Gemini Multimodal extracts text → intelligent date parser finds MFG/EXP dates → returns structured JSON.
- 📊 **Barcode / QR Scanning**: Instant Open Food Facts barcode recognition with optimized lightweight payloads and thread-safe in-memory caching.
- 🧠 **AI & Smart Shelf-Life Engine**: Tiered shelf life estimation combining Gemini 2.5 Flash LLM with an expanded local database of 50+ food, medicine, and personal care categories.
- 🔍 **Camera OCR Date Parser**: Intelligent extraction of MFG and EXP dates from noisy camera text, supporting standard ISO, textual month names (`01 SEP 2026`, `EXP OCT 2026`), and Month-Year packaging formats (`MM/YYYY`).
- 🔔 **Scheduled Expiry Notifications**: Daily cron job (APScheduler) queries Supabase for items expiring in 1, 3, and 7 days — writes in-app notifications for all affected users.
- 👥 **Group & Pantry Sharing**: Multi-tenant group spaces (Home, Office, Hostel, Gym, Custom) with role-based access control (Admin / Member), unique invite codes, and member management.
- 📊 **Inventory & Freshness Tracking**: Real-time status computation (`fresh`, `expiring_soon`, `expired`), search with SQL wildcard escaping, category/storage location filtering, and dedicated dashboard analytics summaries.
- 🛡️ **Hardened Security**:
  - Proxy-aware rate limiter with memory leak protection (`X-Forwarded-For`) on auth, group join, and AI/OCR scan endpoints.
  - IDOR protected group and inventory access control.
  - Cross-date integrity validation (`mfg_date <= expiry_date`).
  - Comprehensive database indexing on foreign keys and filter fields.

---

## 🛠️ Tech Stack

- **Framework**: FastAPI (Python 3.11+)
- **Database ORM**: SQLAlchemy 2.0 (PostgreSQL / Supabase + SQLite dialect-aware support)
- **Validation**: Pydantic v2
- **Authentication**: Python-Jose (JWT), Passlib (PBKDF2-SHA256), PyJWT (Supabase JWT validation)
- **OCR & AI**: Google Gemini 2.5 Flash Multimodal API (label text extraction & shelf-life estimation)
- **External APIs**: Open Food Facts (barcode lookup)
- **Scheduling**: APScheduler (daily expiry cron job)
- **Supabase**: supabase-py (notification writes, cross-user queries)
- **Testing**: Pytest & HTTPX TestClient

---

## 🚀 Getting Started

### 1. Clone & Setup Environment

```bash
git clone https://github.com/anas-fareedi/Expirify.git
cd Expirify

# Create and activate virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

```env
# Required — Core
SUPABASE_DB_URL=postgresql://postgres:[PASSWORD]@db.[PROJECT-REF].supabase.co:5432/postgres
SECRET_KEY=your_secure_random_jwt_secret_key
# Set explicit frontend origins in production (avoid * in production)
ALLOWED_ORIGINS=http://localhost:3000,http://localhost:5173
GEMINI_API_KEY=your_gemini_api_key_here

# Required — Supabase Integration (for notifications & frontend auth)
SUPABASE_URL=https://[PROJECT-REF].supabase.co
SUPABASE_SERVICE_ROLE_KEY=your_service_role_key_here
SUPABASE_JWT_SECRET=your_jwt_secret_here
```

### 3. Create Notifications Table

Run the SQL migration in your Supabase SQL Editor:

```bash
# File: migrations/001_create_notifications_table.sql
```

### 4. Run Development Server

```bash
uvicorn APP.main:app --reload --host 0.0.0.0 --port 8000
```

- **Interactive API Docs (Swagger UI)**: `http://127.0.0.1:8000/docs`
- **ReDoc Documentation**: `http://127.0.0.1:8000/redoc`

---

## 📡 API Endpoints Summary

### Public (No Auth Required)
| Method | Endpoint | Description |
|:-------|:---------|:------------|
| GET | `/` | Root — API status & endpoint list |
| GET | `/health` | Health check |
| POST | `/scan-barcode` | Barcode lookup via Open Food Facts |
| POST | `/estimate-expiry` | AI shelf life estimation |
| POST | `/extract-label` | OCR text date parsing |

### Image OCR (Optional Supabase Auth)
| Method | Endpoint | Description |
|:-------|:---------|:------------|
| POST | `/api/v1/scan` | Upload label image → OCR → structured dates |

### Notifications (Supabase JWT Required)
| Method | Endpoint | Description |
|:-------|:---------|:------------|
| GET | `/api/v1/notifications` | List user's notifications |
| GET | `/api/v1/notifications/unread-count` | Unread badge count |
| PUT | `/api/v1/notifications/{id}/read` | Mark notification as read |
| PUT | `/api/v1/notifications/mark-all-read` | Mark all as read |

### Admin (Supabase JWT Required)
| Method | Endpoint | Description |
|:-------|:---------|:------------|
| POST | `/api/v1/admin/run-expiry-check` | Manually trigger expiry cron |

### Standalone Auth (Custom JWT)
| Method | Endpoint | Description |
|:-------|:---------|:------------|
| POST | `/signup` | Register with email/phone |
| POST | `/login` | Login with email/phone |
| GET | `/me` | Get current user profile |

### Groups & Products (Custom JWT Required)
See [API_DOCUMENTATION.md](API_DOCUMENTATION.md) for full details.

---

## 🧪 Running Automated Tests

```bash
pytest -v
```

---

## 📖 API Documentation

Detailed endpoint schemas, request/response models, and frontend integration examples are available in [API_DOCUMENTATION.md](API_DOCUMENTATION.md).

---

## 📄 License

Distributed under the MIT License. See [LICENSE](LICENSE) for more information.