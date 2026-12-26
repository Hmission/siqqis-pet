@echo off
REM siqqisSIQQIS_CORE · Interactive Launcher (Windows)
REM SSOT: <业务仓>\siqqis_core\release_scripts\run.bat
REM SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md (3)
setlocal
title siqqisSIQQIS_CORE Launcher
:menu
cls
echo ============================================================
echo   siqqisSIQQIS_CORE Launcher  -  v0.9.2
echo ============================================================
echo.
echo   [1] SIQQIS_CORE Admin     (port 8100  zero-npm     recommended)
echo   [2] King Console   (port 8099  Node 18+ auto-build, fallback ok)
echo   [3] King Daemon    (background only, no UI)
echo   [4] Stop all       (kill port 8099 + 8100)
echo   [Q] Quit
echo.
set /p choice="Choose: "
if /i "%choice%"=="1" (call "%~dp0run-siqqis_core-admin.bat" & goto end)
if /i "%choice%"=="2" (call "%~dp0run-king-console.bat" & goto end)
if /i "%choice%"=="3" (call "%~dp0run-king-daemon.bat" & goto end)
if /i "%choice%"=="4" (call "%~dp0stop.bat" & goto menu)
if /i "%choice%"=="Q" goto end
goto menu
:end
endlocal
exit /b 0
