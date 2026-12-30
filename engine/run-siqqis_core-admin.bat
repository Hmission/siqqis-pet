@echo off
REM [LEGACY] direct launch: full profile on port 8888 (no admin UI assets shipped; desktop pet does NOT need 8888)
REM Desktop pet is the only primary UI; this script is legacy diagnostic only.
setlocal
cd /d "%~dp0"
where python >nul 2>&1
if errorlevel 1 (
    echo [run-siqqis_core-admin] Python not found in PATH. Install Python 3.10+ and retry.
    endlocal & exit /b 3
)
set "PYTHONPATH=%CD%;%PYTHONPATH%"
python scripts\siqqis_core\ensure_siqqis_core_bundle_data_seeds.py
if errorlevel 1 (
    echo [run-siqqis_core-admin] data seed init failed.
    endlocal & exit /b 6
)
REM Quick port probe (advisory; uvicorn will own the real bind error)
netstat -ano | findstr /R /C:":8888 .*LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo [run-siqqis_core-admin] WARNING: port 8888 is already in use. uvicorn may fail to bind.
    echo                 Run stop.bat to kill previous instance, or pass a different --port.
)
echo [siqqis] Starting: python -m siqqis_core.api.serve --port 8888
python -m siqqis_core.api.serve --port 8888
set EC=%ERRORLEVEL%
endlocal & exit /b %EC%
