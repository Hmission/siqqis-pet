@echo off
rem Build the desktop pet launcher (output name lives in build.ps1).
rem Thin wrapper: PowerShell keeps the non-ASCII output filename correct under any cmd code page.
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1"
if errorlevel 1 exit /b 1
endlocal
