@echo off
REM [LEGACY] siqqis engine diagnostic launcher (NOT required by desktop pet)
REM Desktop pet is the only primary UI: npm start / 硅炁桌宠.exe (core 127.0.0.1:8899 auto-started).
setlocal
title siqqis engine legacy launcher
:menu
cls
echo ============================================================
echo   LEGACY diagnostic launchers (desktop pet does not need these)
echo ============================================================
echo.
echo   [1] full profile API on 8888 (no admin UI page)
echo   [2] King Console on 8099 (legacy)
echo   [3] King Daemon background (legacy)
echo   [4] Stop 8099 + 8888 listeners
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
