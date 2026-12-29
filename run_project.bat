@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ========================================================
echo   AI Document Intelligence System - Startup
echo   Working dir: %CD%
echo ========================================================
echo.

if exist ".venv\Scripts\python.exe" goto :venv_ready

echo [1/5] Creating Python virtual environment (.venv)...
python -m venv .venv
if errorlevel 1 goto :err_venv
goto :venv_done

:venv_ready
echo [1/5] Existing .venv found. Skipping creation.

:venv_done
echo [2/5] Activating virtual environment...
call ".venv\Scripts\activate.bat"
if errorlevel 1 goto :err_activate

if not exist ".env" (
    if exist ".env.example" (
        echo [ENV] Creating .env from .env.example...
        copy /Y ".env.example" ".env" >nul
        if errorlevel 1 goto :err_env
    ) else (
        echo [WARN] Neither .env nor .env.example found. Using defaults/env vars.
    )
) else (
    echo [ENV] Existing .env found. Keeping current settings.
)

if exist ".env" (
    for /f "usebackq eol=# tokens=1* delims==" %%A in (".env") do (
        if not "%%A"=="" (
            set "%%A=%%B"
        )
    )
)

echo [3/5] Installing / verifying dependencies from requirements.txt...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :err_pip

set "LLM_DIR=E:\localAI\llm"
set "LLAMAFILE=%LLM_DIR%\llamafile-0.10.5.exe"
set "MODEL=%LLM_DIR%\Qwen3.5-2B-Q4_K_M.gguf"
set "LLM_PRIMARY_URL=http://127.0.0.1:8080/v1"
set "LLM_CODER_URL=http://127.0.0.1:8080/v1"
set "DB_PATH=data\doc_intelligence.db"
set "PYTHONPATH=%CD%"

echo [4/5] Checking local LLM server on :8080...
powershell -NoProfile -Command "Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:8080/v1/models | Out-Null" >nul 2>&1
if not errorlevel 1 goto :llm_ready

if not exist "%LLAMAFILE%" goto :llm_missing
if not exist "%MODEL%" goto :llm_missing

echo Starting Qwen3.5-2B-Q4_K_M.gguf on http://127.0.0.1:8080 ...
start "llamafile-8080-qwen3.5-2b" cmd /k ""%LLAMAFILE%" --server --host 127.0.0.1 --port 8080 -m "%MODEL%" -c 4096 -ngl 20 --threads 6"

set /a "_llm_tries=0"
:wait_llm
set /a "_llm_tries+=1"
timeout /t 2 /nobreak >nul
powershell -NoProfile -Command "Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:8080/v1/models | Out-Null" >nul 2>&1
if not errorlevel 1 goto :llm_ready
if %_llm_tries% LSS 25 goto :wait_llm

echo [WARN] LLM :8080 did not finish starting in time. Enabling LLM_FALLBACK_MODE=true.
set "LLM_FALLBACK_MODE=true"
goto :llm_done

:llm_missing
echo [WARN] Missing llamafile or Qwen3.5-2B-Q4_K_M.gguf in %LLM_DIR%. Enabling LLM_FALLBACK_MODE=true.
set "LLM_FALLBACK_MODE=true"
goto :llm_done

:llm_ready
echo [OK] Local LLM :8080 is ready. Using live local extraction.
set "LLM_FALLBACK_MODE=false"

:llm_done
echo [4b/5] Checking dedicated embedding server on :8081...
if "%EMBED_PORT%"=="" set "EMBED_PORT=8081"
if "%EMBED_GGUF%"=="" set "EMBED_GGUF=%LLM_DIR%\bge-small-en-v1.5-q8_0.gguf"
if "%EMBED_GGUF_URL%"=="" set "EMBED_GGUF_URL=https://huggingface.co/ggml-org/bge-small-en-v1.5-Q8_0-GGUF/resolve/main/bge-small-en-v1.5-q8_0.gguf"
if "%LLM_EMBEDDING_MODEL%"=="" set "LLM_EMBEDDING_MODEL=bge-small-en-v1.5"

powershell -NoProfile -Command "Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:%EMBED_PORT%/v1/models | Out-Null" >nul 2>&1
if not errorlevel 1 goto :embed_ready

if not exist "%LLAMAFILE%" goto :embed_missing

if not exist "%EMBED_GGUF%" (
    if not exist "%LLM_DIR%" mkdir "%LLM_DIR%" >nul 2>&1
    set "EMBED_TMP=%EMBED_GGUF%.part"
    if exist "!EMBED_TMP!" del /f /q "!EMBED_TMP!" >nul 2>&1

    echo [INFO] Embedding GGUF not found. Downloading to "%EMBED_GGUF%"...
    where curl.exe >nul 2>&1
    if not errorlevel 1 (
        curl.exe -fSL --retry 3 --connect-timeout 20 -A "Mozilla/5.0" -o "!EMBED_TMP!" "%EMBED_GGUF_URL%"
    ) else (
        powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri '%EMBED_GGUF_URL%' -OutFile '!EMBED_TMP!'"
    )

    if errorlevel 1 (
        if exist "!EMBED_TMP!" del /f /q "!EMBED_TMP!" >nul 2>&1
        echo [WARN] Failed to download embedding GGUF.
        goto :embed_missing
    )

    if not exist "!EMBED_TMP!" (
        echo [WARN] Downloaded temp file missing.
        goto :embed_missing
    )

    for %%F in ("!EMBED_TMP!") do set "_dl_size=%%~zF"
    if !_dl_size! LSS 10000000 (
        echo [WARN] Downloaded file too small ^(!_dl_size! bytes^). Removing incomplete file.
        del /f /q "!EMBED_TMP!" >nul 2>&1
        goto :embed_missing
    )

    move /Y "!EMBED_TMP!" "%EMBED_GGUF%" >nul
    if errorlevel 1 (
        echo [WARN] Failed to finalize embedding GGUF download.
        goto :embed_missing
    )
    echo [OK] Downloaded embedding GGUF ^(!_dl_size! bytes^).
)

echo Starting embedding model on http://127.0.0.1:%EMBED_PORT% ...
start "llamafile-%EMBED_PORT%-embed" cmd /k ""%LLAMAFILE%" --server --host 127.0.0.1 --port %EMBED_PORT% --embeddings -m "%EMBED_GGUF%" -c 512 --threads 4"

set /a "_emb_tries=0"
:wait_embed
set /a "_emb_tries+=1"
timeout /t 2 /nobreak >nul
powershell -NoProfile -Command "Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:%EMBED_PORT%/v1/models | Out-Null" >nul 2>&1
if not errorlevel 1 goto :embed_ready
if %_emb_tries% LSS 20 goto :wait_embed

echo [WARN] Embedding server :%EMBED_PORT% did not start in time. Using SentenceTransformer/hash fallback.
set "LLM_EMBEDDING_URL="
goto :embed_done

:embed_missing
echo [INFO] Embedding server unavailable at "%EMBED_GGUF%". Skipping :%EMBED_PORT% (using SentenceTransformer/hash fallback).
set "LLM_EMBEDDING_URL="
goto :embed_done

:embed_ready
echo [OK] Embedding server :%EMBED_PORT% is ready.
set "LLM_EMBEDDING_URL=http://127.0.0.1:%EMBED_PORT%/v1"

:embed_done
echo.
echo [5/5] Starting FastAPI server on http://127.0.0.1:8003 ...
echo       UI:      http://127.0.0.1:8003/
echo       Swagger: http://127.0.0.1:8003/docs
echo       Press Ctrl+C to stop.
echo.

".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8003 --reload
if errorlevel 1 goto :err_server
goto :end

:err_venv
echo [ERROR] Failed to create virtual environment. Check that Python is in PATH.
goto :pause_end

:err_activate
echo [ERROR] Failed to activate .venv\Scripts\activate.bat.
goto :pause_end

:err_env
echo [ERROR] Failed to copy .env.example to .env.
goto :pause_end

:err_pip
echo [ERROR] pip install failed. See output above.
goto :pause_end

:err_server
echo [ERROR] Server exited with an error.

:pause_end
pause

:end
endlocal
