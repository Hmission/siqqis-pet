@echo off
rem Siqqis Pet launcher (double-click to start).
rem 1) Clear ELECTRON_RUN_AS_NODE: if inherited, electron degrades to plain node,
rem    `app` becomes undefined and main.js dies with a TypeError.
rem 2) The default pack is NOT hardcoded here: it comes from
rem    apps/pet/public/petpacks/index.json ("default": true).
rem 3) `start` detaches the window from this console.
rem 4) PET_LAB is the legacy workshop switch. The product plan says it should be
rem    replaced by scripts/doctor.mjs capability checks; kept for now so the
rem    workshop endpoints still mount. Remove once doctor lands.
setlocal
set ELECTRON_RUN_AS_NODE=
set PET_LAB=1
cd /d "%~dp0"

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