# siqqisSIQQIS_CORE · Interactive Launcher (PowerShell)
# SSOT: siqqis_core/release_scripts/run.ps1
# SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md (3)
[CmdletBinding()] param()
$ErrorActionPreference = 'Continue'
Set-Location -Path $PSScriptRoot

while ($true) {
    Clear-Host
    Write-Host "============================================================"
    Write-Host "  siqqisSIQQIS_CORE Launcher  -  v0.9.2"
    Write-Host "============================================================"
    Write-Host ""
    Write-Host "  [1] SIQQIS_CORE Admin     (port 8100 · zero-npm · recommended)"
    Write-Host "  [2] King Console   (port 8099 · Node 18+ auto-build, fallback ok)"
    Write-Host "  [3] King Daemon    (background only, no UI)"
    Write-Host "  [4] Stop all       (kill port 8099 + 8100)"
    Write-Host "  [Q] Quit"
    Write-Host ""
    $choice = Read-Host "Choose"
    switch -Regex ($choice) {
        '^1$' { & (Join-Path $PSScriptRoot 'run-siqqis_core-admin.bat'); return }
        '^2$' { & (Join-Path $PSScriptRoot 'run-king-console.bat'); return }
        '^3$' { & (Join-Path $PSScriptRoot 'run-king-daemon.bat'); return }
        '^4$' { & (Join-Path $PSScriptRoot 'stop.bat') }
        '^[Qq]$' { return }
        default { }
    }
}
