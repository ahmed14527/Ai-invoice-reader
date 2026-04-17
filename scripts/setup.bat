@echo off
REM ─────────────────────────────────────────────────────────────────────────
REM  setup.bat  —  First-time setup for AI Invoice Reader on Windows
REM  Run this once after cloning the project.
REM ─────────────────────────────────────────────────────────────────────────

echo [1/5] Creating virtual environment...
python -m venv venv
if errorlevel 1 (echo ERROR: Python not found. Install from https://python.org && exit /b 1)

echo [2/5] Activating virtual environment...
call venv\Scripts\activate.bat

echo [3/5] Installing Python dependencies...
pip install -r requirements.txt
if errorlevel 1 (echo ERROR: pip install failed && exit /b 1)

echo [4/5] Downloading spaCy English model...
python -m spacy download en_core_web_sm

echo [5/5] Copying .env file...
if not exist .env (
    copy .env.example .env
    echo  .env created. Open it and set your SECRET_KEY and database settings.
) else (
    echo  .env already exists, skipping.
)

echo.
echo ====================================================
echo  Setup complete!
echo.
echo  Next steps:
echo   1. Edit .env with your settings
echo   2. Make sure PostgreSQL and Redis are running
echo   3. Run: scripts\dev.bat
echo ====================================================
