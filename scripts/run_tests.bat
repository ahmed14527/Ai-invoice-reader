@echo off
REM ─────────────────────────────────────────────────────────────────────────
REM  run_tests.bat  —  Run the full test suite on Windows
REM ─────────────────────────────────────────────────────────────────────────

call venv\Scripts\activate.bat

echo Running tests with coverage...
pytest tests/ -v --tb=short --cov=apps --cov-report=term-missing
