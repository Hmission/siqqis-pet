<#
SIQQIS_CORE Guardian · Windows 停机 v0.1

两种模式:
  powershell -File scripts\guardian\stop_guardian_windows.ps1           # 优雅 · 写 off_flag · 等最多 60s
  powershell -File scripts\guardian\stop_guardian_windows.ps1 -Force    # 直接杀 PID

推荐用默认 · 让 daemon 按 tick 自检 off_flag 后自己退
#>

param(
    [switch]$Force,
    [int]$WaitSeconds = 60
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path

$pidFile = Join-Path $repoRoot 'data\guardian\guardian.pid'
$offFlag = Join-Path $repoRoot 'data\control\guardian_off.flag'

if (-not (Test-Path $pidFile)) {
    Write-Host "[guardian] 没有 pid 文件 · 可能已停"
    # 仍然清理 off flag 不留垃圾
    exit 0
}

$pidVal = (Get-Content $pidFile | Select-Object -First 1) -as [int]
if (-not $pidVal) {
    Write-Host "[guardian] pid 文件损坏 · 删除"
    Remove-Item $pidFile -ErrorAction SilentlyContinue
    exit 0
}

try {
    $proc = Get-Process -Id $pidVal -ErrorAction Stop
} catch {
    Write-Host "[guardian] PID=$pidVal 已不在 · 清理 pid 文件"
    Remove-Item $pidFile -ErrorAction SilentlyContinue
    exit 0
}

if ($Force) {
    Write-Host "[guardian] -Force · 直接杀 PID=$pidVal" -ForegroundColor Yellow
    Stop-Process -Id $pidVal -Force
    Remove-Item $pidFile -ErrorAction SilentlyContinue
    exit 0
}

# 优雅: 写 off flag · 等 daemon 自己退
$ctlDir = Split-Path $offFlag -Parent
if (-not (Test-Path $ctlDir)) { New-Item -ItemType Directory -Path $ctlDir -Force | Out-Null }
Set-Content -Path $offFlag -Value "stop @ $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" -Encoding UTF8
Write-Host "[guardian] 写入 $offFlag · 等最多 $WaitSeconds 秒让 daemon 优雅退"

$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 2
    try {
        $proc = Get-Process -Id $pidVal -ErrorAction Stop
    } catch {
        Write-Host "[guardian] PID=$pidVal 已退 · 清理"
        Remove-Item $pidFile -ErrorAction SilentlyContinue
        Write-Host "[guardian] off flag 保留 · 下次启动前需 Remove-Item $offFlag"
        exit 0
    }
}

Write-Host "[guardian] 超时 · daemon 未退 · 降级 -Force"
try { Stop-Process -Id $pidVal -Force } catch {}
Remove-Item $pidFile -ErrorAction SilentlyContinue
