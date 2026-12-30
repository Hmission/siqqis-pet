REM [LEGACY] 8099 smoke test (diagnostic only)
@echo off
REM B-tier smoke: 8099 实启烟测 · v0.9.5 W5 · ADR-0016
REM Behavior: spawn 8099 -> wait listen -> 9 assertions -> kill -> exit code
REM SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md §四.6
REM SSOT: bundle/scripts/smoke/smoke_king_console_8099.py
setlocal EnableDelayedExpansion
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
    echo [smoke-king-console] Python not found in PATH. Install Python 3.10+ and retry.
    endlocal & exit /b 3
)

if not exist "king_console\app.py" (
    echo [smoke-king-console] king_console\app.py not found. Run siqqis-siqqis_core init first.
    endlocal & exit /b 5
)

if not exist "scripts\smoke\smoke_king_console_8099.py" (
    echo [smoke-king-console] scripts\smoke\smoke_king_console_8099.py not found. Bundle not refreshed.
    endlocal & exit /b 5
)

echo [smoke-king-console] Running 9-assertion smoke test on 8099 ^(auto-start/stop^) ...
python scripts\smoke\smoke_king_console_8099.py --bundle-root "%CD%" --port 8099
set EC=%ERRORLEVEL%

if %EC% EQU 0 (
    echo [smoke-king-console] 9/9 PASS . release-ready
) else if %EC% EQU 1 (
    echo [smoke-king-console] FAIL . some assertions failed . see output above
) else (
    echo [smoke-king-console] INFRA error . app.py spawn or 8099 bind failed ^(exit %EC%^)
)

endlocal & exit /b %EC%
