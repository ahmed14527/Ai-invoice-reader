# AI Invoice Reader API

A production-grade Django REST API that accepts invoice images and extracts
structured data using OCR + NLP. Supports English and Arabic invoices.

> **Windows users:** This guide covers both running with Docker Desktop (recommended)
> and running locally without Docker. Read the relevant section for your setup.

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                         Nginx (port 80)                         │
└───────────────────────┬─────────────────────────────────────────┘
                        │
              ┌─────────▼──────────┐
              │  Django + Gunicorn  │  ← REST API (port 8000)
              └─────────┬──────────┘
                        │ dispatch task
              ┌─────────▼──────────┐      ┌──────────────────────┐
              │   Redis (broker)    │◄────►│   Celery Worker       │
              └────────────────────┘      │  OCR + NLP pipeline   │
              ┌─────────────────────┐     └──────────────────────┘
              │   PostgreSQL         │
              └─────────────────────┘
```

### Processing Pipeline

```
POST /api/v1/invoices/
        │
        ▼
  [1] Validate & Save image
        ▼
  [2] Dispatch Celery task  ──► status: processing
        ▼  (async)
  [3] OpenCV preprocessing
      Grayscale → Denoise → Adaptive Threshold → Deskew
        ▼
  [4] Tesseract OCR  (eng + ara)
        ▼
  [5] Parser Service
      Regex (amounts/dates) + spaCy NER (vendor) + table heuristics
        ▼
  [6] Confidence Scoring
        ▼
  [7] Save to DB  ──► status: completed
```

---

## Project Structure

```
ai_invoice_reader/
├── config/
│   ├── settings.py          # Django settings (env-driven)
│   ├── urls.py
│   ├── celery.py
│   └── wsgi.py
│
├── apps/
│   └── invoices/
│       ├── models.py        # Invoice, InvoiceData, LineItem
│       ├── views.py         # DRF API views
│       ├── serializers.py
│       ├── repositories.py  # DB access layer
│       ├── tasks.py         # Celery async tasks
│       ├── exceptions.py
│       ├── admin.py
│       ├── urls.py
│       └── services/
│           ├── ocr_service.py
│           ├── parser_service.py
│           └── invoice_processing_service.py
│
├── tests/
│   ├── conftest.py
│   ├── test_ocr_service.py
│   ├── test_parser_service.py
│   ├── test_views.py
│   └── test_repositories.py
│
├── scripts/                 # Windows .bat helper scripts
│   ├── setup.bat
│   ├── dev.bat
│   ├── celery_worker.bat
│   └── run_tests.bat
│
├── docker/
│   └── entrypoint.sh        # Used inside Docker only (Linux)
├── nginx/
│   └── nginx.conf
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

---

## Option A — Docker Desktop (Recommended for Windows)

This is the easiest way to run the full stack on Windows.
Docker handles PostgreSQL, Redis, Tesseract, and everything else inside Linux containers.

### Prerequisites

- [Docker Desktop for Windows](https://www.docker.com/products/docker-desktop/)
  (enable WSL 2 backend during install — it's the default)
- Git for Windows (or download the zip)

### Steps

**1. Copy the environment file**

Open PowerShell or Command Prompt in the project folder:

```powershell
copy .env.example .env
```

Edit `.env` — at minimum change `SECRET_KEY` to any long random string.
You do **not** need to change `TESSERACT_CMD` or `DATABASE_URL` for Docker — those
are overridden inside the containers automatically.

**2. Build and start all services**

```powershell
docker compose up --build -d
```

First build takes ~5 minutes (downloads Tesseract + Arabic language pack).
Subsequent starts are fast.

**3. Verify everything is running**

```powershell
docker compose ps
```

All services should show `running` or `healthy`.

```powershell
curl http://localhost/api/v1/health/
# {"status":"healthy","checks":{"database":"ok","redis":"ok"}}
```

**4. Open the API docs**

- Swagger UI: http://localhost/api/docs/
- ReDoc: http://localhost/api/redoc/
- Django Admin: http://localhost/admin/
- Flower (Celery monitor): http://localhost:5555 (login: admin / admin)

**5. Stop all services**

```powershell
docker compose down
```

To also delete all data (database, uploads):

```powershell
docker compose down -v
```

---

## Option B — Local Development on Windows (No Docker)

Use this if you want to run Django directly on Windows with your local Python.

### Prerequisites

Install these before continuing:

| Tool              | Download                                      | Notes                                 |
| ----------------- | --------------------------------------------- | ------------------------------------- |
| Python 3.11+      | https://python.org                            | Tick "Add to PATH" during install     |
| PostgreSQL 15     | https://www.postgresql.org/download/windows/  | Note your password                    |
| Redis for Windows | https://github.com/tporadowski/redis/releases | Download the `.msi` installer         |
| Tesseract OCR     | https://github.com/UB-Mannheim/tesseract/wiki | **See Tesseract install notes below** |
| Git               | https://git-scm.com                           | Optional                              |

#### Tesseract Install Notes (Windows)

1. Download the installer from https://github.com/UB-Mannheim/tesseract/wiki
2. Run the installer
3. On the **"Choose Components"** screen, expand **"Additional language data"** and tick:
   - **English** (default, already ticked)
   - **Arabic** (scroll down to find `ara`)
4. Default install path: `C:\Program Files\Tesseract-OCR\tesseract.exe`
   — if you change the path, update `TESSERACT_CMD` in your `.env`

#### Redis Install Notes (Windows)

After installing Redis, start it as a Windows service:

```powershell
# In an Administrator PowerShell:
redis-server --service-install
redis-server --service-start
```

Or just run it manually in a separate terminal:

```powershell
redis-server
```

### Setup Steps

**1. Run the automated setup script**

Open Command Prompt in the project folder:

```bat
scripts\setup.bat
```

This creates a virtual environment, installs all packages, downloads the spaCy
English model, and copies `.env.example` to `.env`.

**2. Configure your `.env`**

Edit `.env` and update these values for local development:

```env
SECRET_KEY=any-long-random-string-here

# Use localhost instead of "db" (the Docker service name)
DATABASE_URL=postgresql://invoice_user:invoice_pass@localhost:5432/invoice_db

# Use localhost instead of "redis"
REDIS_URL=redis://localhost:6379/0
CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/1

# Windows Celery pool (do not change for local dev)
CELERY_WORKER_POOL=solo

# Your Tesseract path (default shown — adjust if different)
TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe
```

**3. Create the PostgreSQL database**

Open pgAdmin or run in a terminal (adjust password as needed):

```sql
CREATE USER invoice_user WITH PASSWORD 'invoice_pass';
CREATE DATABASE invoice_db OWNER invoice_user;
```

**4. Run database migrations**

```bat
call venv\Scripts\activate.bat
python manage.py migrate
```

**5. Start the Django dev server**

```bat
scripts\dev.bat
```

Server runs at: http://127.0.0.1:8000

**6. Start the Celery worker** (in a separate Command Prompt window)

```bat
scripts\celery_worker.bat
```

> **Windows note:** Celery uses `--pool=solo` on Windows because the default
> `prefork` pool requires Unix `fork()` which Windows does not support.
> `solo` is single-threaded and fine for development. For production
> concurrency on Windows install `gevent` (`pip install gevent`) and change
> the pool to `gevent` in `.env`.

**7. Open the API docs**

- Swagger UI: http://127.0.0.1:8000/api/docs/
- Django Admin: http://127.0.0.1:8000/admin/

---

## API Reference

### Upload Invoice

```
POST /api/v1/invoices/
Content-Type: multipart/form-data

image: <file>   (JPEG, PNG, TIFF, WebP — max 10 MB)
```

**Response 202**

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "processing",
  "original_filename": "invoice_jan_2024.jpg",
  "file_size": 245760,
  "task_id": "b3d5f7a1-...",
  "data": null,
  "created_at": "2024-01-15T10:30:00Z"
}
```

---

### Get Invoice (with extracted data)

```
GET /api/v1/invoices/{id}/
```

**Response 200**

```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "completed",
  "data": {
    "vendor_name": "Acme Corporation",
    "invoice_number": "INV-2024-0042",
    "invoice_date": "2024-01-15",
    "due_date": "2024-02-15",
    "subtotal": "2200.00",
    "tax_amount": "220.00",
    "total_amount": "2420.00",
    "currency": "USD",
    "language": "en",
    "line_items": [
      {
        "description": "Consulting Services",
        "quantity": "10.000",
        "unit_price": "150.00",
        "total_price": "1500.00",
        "confidence": 0.85
      }
    ],
    "overall_confidence": 0.888,
    "field_confidence": {
      "vendor_name": 1.0,
      "total_amount": 1.0,
      "invoice_date": 1.0,
      "line_items": 1.0,
      "invoice_number": 1.0,
      "ocr_avg": 0.92
    }
  },
  "processed_at": "2024-01-15T10:30:05Z"
}
```

---

### Other Endpoints

| Method | Endpoint                           | Description                         |
| ------ | ---------------------------------- | ----------------------------------- |
| `GET`  | `/api/v1/invoices/`                | List invoices (`?status=completed`) |
| `POST` | `/api/v1/invoices/{id}/reprocess/` | Re-trigger OCR for failed invoice   |
| `GET`  | `/api/v1/health/`                  | DB + Redis health check             |
| `GET`  | `/api/docs/`                       | Swagger UI                          |
| `GET`  | `/api/redoc/`                      | ReDoc                               |

---

## Invoice Status Flow

```
PENDING ──► PROCESSING ──► COMPLETED
                │
                └──► FAILED ──► reprocess ──► PROCESSING
```

---

## Running Tests

**With Docker:**

```powershell
docker compose exec api pytest tests/ -v --tb=short
```

**Locally on Windows:**

```bat
scripts\run_tests.bat
```

Or manually:

```bat
call venv\Scripts\activate.bat
pytest tests/ -v --tb=short --cov=apps --cov-report=term-missing
```

---

## Environment Variables

| Variable             | Default                                        | Description                                                                |
| -------------------- | ---------------------------------------------- | -------------------------------------------------------------------------- |
| `SECRET_KEY`         | (required)                                     | Django secret key                                                          |
| `DEBUG`              | `False`                                        | Enable debug mode                                                          |
| `DATABASE_URL`       | —                                              | PostgreSQL connection string                                               |
| `REDIS_URL`          | `redis://redis:6379/0`                         | Redis URL                                                                  |
| `TESSERACT_CMD`      | `C:\Program Files\Tesseract-OCR\tesseract.exe` | Tesseract binary path                                                      |
| `CELERY_WORKER_POOL` | `solo`                                         | `solo` for Windows dev, `prefork` inside Docker, `gevent` for Windows prod |
| `MAX_UPLOAD_SIZE_MB` | `10`                                           | Max invoice upload size                                                    |
| `SENTRY_DSN`         | (optional)                                     | Sentry error tracking DSN                                                  |

---

## Windows-Specific Notes

| Issue                            | Solution                                                                                       |
| -------------------------------- | ---------------------------------------------------------------------------------------------- |
| Celery worker crashes on Windows | Use `--pool=solo` (already set in `celery_worker.bat`)                                         |
| Tesseract not found              | Check `TESSERACT_CMD` in `.env` matches your actual install path                               |
| Arabic text not extracted        | Re-run Tesseract installer and tick Arabic under "Additional language data"                    |
| Port 80 already in use           | Edit `docker-compose.yml` and change `"80:80"` to e.g. `"8080:80"`                             |
| Redis connection refused         | Start Redis: run `redis-server` in a terminal or start the Windows service                     |
| `psycopg2` install fails         | Install Visual C++ Build Tools from https://visualstudio.microsoft.com/visual-cpp-build-tools/ |

---

## Production Checklist

- [ ] Set `SECRET_KEY` to a 50+ character random string
- [ ] Set `DEBUG=False`
- [ ] Set `ALLOWED_HOSTS` to your domain
- [ ] Configure `SENTRY_DSN`
- [ ] Mount media volume to persistent storage (or configure S3)
- [ ] Change Flower credentials from `admin:admin`
- [ ] Use a managed PostgreSQL instance

---

## Technology Stack

| Layer            | Technology                                            |
| ---------------- | ----------------------------------------------------- |
| API Framework    | Django 4.2 + DRF 3.15                                 |
| Database         | PostgreSQL 15                                         |
| Task Queue       | Celery 5 + Redis 7                                    |
| OCR Engine       | Tesseract 5 (pytesseract)                             |
| Image Processing | OpenCV 4.9                                            |
| NLP / NER        | spaCy 3.7                                             |
| API Docs         | drf-spectacular (Swagger + ReDoc)                     |
| Web Server       | Gunicorn + Nginx (Docker) / Django dev server (local) |
| Containers       | Docker Desktop for Windows                            |
