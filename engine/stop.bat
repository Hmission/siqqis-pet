REM [LEGACY] stop 8099 + 8888 legacy listeners (desktop pet does not require these ports)
@echo off
REM Stop 8099 and 8888 listeners (idempotent: no-op when ports are free) · 8888 = SIQQIS_CORE Admin 固定端口（2026-09-04 定调）
REM SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md (3 contract)
setlocal EnableDelayedExpansion
set KILLED=0
for %%P in (8099 8888) do (
    for /f "tokens=5" %%I in ('netstat -ano ^| findstr /R /C:":%%P .* LISTENING" 2^>nul') do (
        if not "%%I"=="0" (
            taskkill /F /PID %%I >nul 2>&1
            if not errorlevel 1 (
                echo [stop] killed PID %%I ^(port %%P^)
                set /a KILLED+=1
            )
        )
    )
)
if %KILLED%==0 (
    echo [stop] no siqqisSIQQIS_CORE listeners on 8099/8888.
) else (
    echo [stop] killed %KILLED% process^(es^).
)
endlocal & exit /b 0
