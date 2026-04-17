@echo off
REM ─────────────────────────────────────────────────────────────────────────
REM  celery_worker.bat  —  Start Celery worker on Windows
REM
REM  Windows IMPORTANT:
REM    Celery does not support the "prefork" pool on Windows.
REM    We force "--pool=solo" here (single-threaded, fine for development).
REM    For production concurrency: pip install gevent
REM    then change --pool=solo  to  --pool=gevent
REM ─────────────────────────────────────────────────────────────────────────

call venv\Scripts\activate.bat

echo Starting Celery worker (pool=solo for Windows compatibility)...
celery -A config worker --loglevel=info --pool=solo
