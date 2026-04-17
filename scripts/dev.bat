@echo off
REM ─────────────────────────────────────────────────────────────────────────
REM  dev.bat  —  Start the Django dev server locally on Windows
REM  Requires: PostgreSQL running, Redis running, venv activated
REM ─────────────────────────────────────────────────────────────────────────

call venv\Scripts\activate.bat

echo Running migrations...
python manage.py migrate --noinput

echo Starting Django development server on http://127.0.0.1:8000
python manage.py runserver 127.0.0.1:8000
