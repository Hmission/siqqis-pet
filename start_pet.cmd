@echo off
rem Siqqis Pet launcher (double-click to start).
rem 1) Clear ELECTRON_RUN_AS_NODE: if inherited, electron degrades to plain node,
rem    `app` becomes undefined and main.js dies with a TypeError.
rem 2) The default pack is NOT hardcoded here: it comes from
rem    apps/pet/public/petpacks/index.json ("default": true).
rem 3) `start` detaches the window from this console.
setlocal
set ELECTRON_RUN_AS_NODE=
cd /d "%~dp0"

rem Optional dev wiring (engine port etc.) — keep in sync with the root launcher exe (see tools/launcher/build.ps1).
if exist "%~dp0launcher.env" for /f "usebackq eol=# tokens=1,* delims==" %%a in ("%~dp0launcher.env") do set "%%a=%%b"

if not exist "node_modules\electron\dist\electron.exe" (
  echo [ERROR] Dependencies missing. Run: npm install
  pause
  exit /b 1
)

if not exist "apps\pet\public\petpacks\index.json" (
  echo [NOTE] Petpack assets not synced yet. The app will show a guide page.
  echo        Run: npm run sync-assets
  echo.
)

start "" "node_modules\electron\dist\electron.exe" .
endlocal