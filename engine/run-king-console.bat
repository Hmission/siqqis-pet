REM [LEGACY] King Console Web UI on 8099 (NOT required by desktop pet; no UI maintenance)
@echo off
REM B-tier direct launch: King Console on port 8099
REM Behavior: probe Node 18+ -> npm install + build (first run) -> start app.py
REM          Node missing or build failed -> fall back to static/index.html (app.py handles)
REM SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md (2.2, 3 fallback)
setlocal EnableDelayedExpansion
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
    echo [run-king-console] Python not found in PATH. Install Python 3.10+ and retry.
    endlocal & exit /b 3
)
set "PYTHONPATH=%CD%;%PYTHONPATH%"
python scripts\siqqis_core\ensure_siqqis_core_bundle_data_seeds.py
if errorlevel 1 (
    echo [run-king-console] data seed init failed.
    endlocal & exit /b 6
)

if not exist "king_console\app.py" (
    echo [run-king-console] king_console\app.py not found. Run siqqis-siqqis_core init first.
    endlocal & exit /b 5
)

REM --- Node probe and optional React build ---
set NEEDS_BUILD=0
if exist "king_console\web_ui\package.json" (
    if not exist "king_console\web_ui\dist\index.html" set NEEDS_BUILD=1
)

if "%NEEDS_BUILD%"=="1" (
    where node >nul 2>&1
    if errorlevel 1 (
        echo [run-king-console] Node.js not found. Falling back to static minimal UI.
        echo                   Install Node.js 18+ then rerun to build the React UI.
    ) else (
        where npm >nul 2>&1
        if errorlevel 1 (
            echo [run-king-console] npm not found. Falling back to static minimal UI.
        ) else (
            echo [run-king-console] First-run React build: npm install + npm run build ^(one-time, a few minutes^)
            pushd "king_console\web_ui"
            if not exist "node_modules" (
                call npm install
                if errorlevel 1 (
                    echo [run-king-console] npm install failed; falling back to static UI.
                    popd
                    goto start_python
                )
            )
            call npm run build
            if errorlevel 1 (
                echo [run-king-console] npm run build failed; falling back to static UI.
            ) else (
                echo [run-king-console] React build OK; serving dist/
            )
            popd
        )
    )
)

:start_python
netstat -ano | findstr /R /C:":8099 .* LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo [run-king-console] WARNING: port 8099 is already in use. app.py may fail to bind.
)
echo [run-king-console] Starting: python king_console\app.py
python king_console\app.py
set EC=%ERRORLEVEL%
endlocal & exit /b %EC%
