<#
SIQQIS_CORE Guardian · Autostart 卸载薄包装器 v0.1

用途:
  与 install_autostart_task.ps1 -Uninstall 功能等价 · 但独立命名
  便于 SOP / docs 直接引用 "卸载脚本 = uninstall_autostart_task.ps1"
  不另造逻辑 · 转调 install 脚本的 -Uninstall 分支 · 单一事实源

使用:
  powershell -File scripts\guardian\uninstall_autostart_task.ps1
  powershell -File scripts\guardian\uninstall_autostart_task.ps1 -TaskName SIQQIS_Guardian
#>

param(
    [string]$TaskName = "SIQQIS_Guardian"
)

$ErrorActionPreference = 'Stop'
$installScript = Join-Path $PSScriptRoot 'install_autostart_task.ps1'

if (-not (Test-Path $installScript)) {
    Write-Host "[uninstall-autostart] ERROR: 找不到 $installScript" -ForegroundColor Red
    exit 1
}

& powershell.exe -ExecutionPolicy Bypass -NoProfile -File $installScript -Uninstall -TaskName $TaskName
exit $LASTEXITCODE
