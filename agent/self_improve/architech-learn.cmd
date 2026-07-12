@echo off
REM ArchiTECH Agent - daily self-improvement (RAG learning).
REM Register as a scheduled task for a nightly run (see SETUP.md).
REM Override ARCHITECH_KB_DIR to point at your Knowledge Brain folder.
setlocal
if "%ARCHITECH_KB_DIR%"=="" (
  echo [architech-learn] ARCHITECH_KB_DIR not set. Set it to your Knowledge Brain folder.
  echo   e.g.  setx ARCHITECH_KB_DIR "C:\path\to\ArchiTECH ( Memory RAG )\ArchiTECH_Knowledge_Brain"
  exit /b 2
)
set "KB=%ARCHITECH_KB_DIR%"
REM Ensure the Qdrant RAG server is up before ingest (idempotent — no-op if running).
if exist "%KB%\.qdrant\start-qdrant.ps1" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%KB%\.qdrant\start-qdrant.ps1"
)
REM Prefer the KB venv python if present, else fall back to system python.
if exist "%KB%\.venv\Scripts\python.exe" (
  "%KB%\.venv\Scripts\python.exe" "%~dp0ingest_daily.py"
) else (
  python "%~dp0ingest_daily.py"
)
endlocal
