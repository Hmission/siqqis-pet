@echo off
rem ============================================================
rem  Siqqis Pet - restart (double-click)
rem
rem  Stops ONLY this repo's electron instances, then starts the
rem  same thing start_pet.cmd would start.
rem  Never kills DSH / IDE / other Electron apps: the match is by
rem  this repo's electron.exe absolute path (see scripts\restart_pet.ps1).
rem
rem  This file is ASCII-only on purpose: a .cmd with CJK text gets
rem  mangled by cmd.exe under legacy code pages. All Chinese output
rem  comes from the PowerShell script instead.
rem ============================================================
setlocal
cd /d "%~dp0"

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\restart_pet.ps1"
set "RC=%ERRORLEVEL%"

if not "%RC%"=="0" (
  echo.
  echo   [FAILED] restart did not complete, exit code %RC%
  echo.
  pause
  endlocal
  exit /b %RC%
)

ping -n 2 127.0.0.1 >nul
endlocal
exit /b 0