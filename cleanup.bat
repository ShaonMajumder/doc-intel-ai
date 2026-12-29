@echo off
setlocal
cd /d "%~dp0"

echo ========================================================
echo   AI Document Intelligence System - Clean Reset
echo   Working dir: %CD%
echo ========================================================
echo.
echo [WARN] Stop uvicorn / FastAPI first so SQLite and uploads
echo        are not locked by an active process.
echo.

for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "STAMP=%%i"

if exist "data\doc_intelligence.db" (
    echo [1/6] Backing up data\doc_intelligence.db to data\doc_intelligence.db.bak_%STAMP% ...
    copy /y "data\doc_intelligence.db" "data\doc_intelligence.db.bak_%STAMP%" >nul
) else (
    echo [1/6] No existing data\doc_intelligence.db to back up.
)

echo [2/6] Removing old SQLite database files...
if exist "data\doc_intelligence.db*" del /f /q "data\doc_intelligence.db*" >nul 2>&1

echo [3/6] Clearing data\uploads...
if exist "data\uploads" (
    rmdir /s /q "data\uploads" >nul 2>&1
)

echo [4/6] Recreating empty data\uploads directory...
mkdir "data\uploads" >nul 2>&1

echo [5/6] Verifying / recreating SQLite schema...
set "PYTHONPATH=%CD%"
set "DB_PATH=%CD%\data\doc_intelligence.db"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "from app.db import init_db, get_conn; init_db(); c = get_conn(); print('Tables:', [r[0] for r in c.execute(\"SELECT name FROM sqlite_master WHERE type='table'\")]); c.close()"
    if errorlevel 1 (
        echo [ERROR] Schema initialization failed.
        pause
        exit /b 1
    )
) else (
    echo [WARN] .venv\Scripts\python.exe not found. Skipping DB init.
    pause
    exit /b 1
)

echo.
set /p "START_SRV=Start FastAPI without --reload now? [Y/N]: "
if /i "%START_SRV%"=="Y" (
    set "LLM_PRIMARY_URL=http://127.0.0.1:8080/v1"
    set "LLM_CODER_URL=http://127.0.0.1:8080/v1"
    echo [6/6] Starting FastAPI server on http://127.0.0.1:8003 ...
    ".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8003
) else (
    echo [6/6] Cleanup and DB init complete. Run uvicorn manually when ready.
    pause
)

endlocal
