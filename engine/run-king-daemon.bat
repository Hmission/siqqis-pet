REM [LEGACY] background daemon (desktop pet uses in-process core_scheduler instead)
@echo off
REM C-tier direct launch: King Agent Daemon (background, no UI)
REM SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md (2.3)
setlocal
cd /d "%~dp0"
where python >nul 2>&1
if errorlevel 1 (
    echo [run-king-daemon] Python not found in PATH. Install Python 3.10+ and retry.
    endlocal & exit /b 3
)
set "PYTHONPATH=%CD%;%PYTHONPATH%"
python scripts\siqqis_core\ensure_siqqis_core_bundle_data_seeds.py
if errorlevel 1 (
    echo [run-king-daemon] data seed init failed.
    endlocal & exit /b 6
)
if not exist "king_agent_daemon.py" (
    echo [run-king-daemon] king_agent_daemon.py not found. Run siqqis-siqqis_core init first.
    endlocal & exit /b 5
)
echo [run-king-daemon] Starting: python king_agent_daemon.py
python king_agent_daemon.py
set EC=%ERRORLEVEL%
endlocal & exit /b %EC%
