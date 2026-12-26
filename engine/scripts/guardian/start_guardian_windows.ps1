<#
SIQQIS_CORE Guardian · Windows 后台启动器 v0.1

用法:
  # 普通启动（常醒）
  powershell -ExecutionPolicy Bypass -File scripts\guardian\start_guardian_windows.ps1

  # 强制 low_power（不论时段 · 30min 一 tick）
  powershell -File scripts\guardian\start_guardian_windows.ps1 -LowPower

  # 先清理旧进程再起
  powershell -File scripts\guardian\start_guardian_windows.ps1 -Force

特点:
  - 用 pythonw.exe · 不占可见窗口 · 关闭 PowerShell 后仍活着
  - PID 写入 data/guardian/guardian.pid · 供 stop 脚本读取
  - stdout/stderr 重定向到 data/guardian/daemon_stdout.log / daemon_stderr.log
  - 如已有活进程 · 默认拒绝重复启动（-Force 覆盖）
  - 启动后立即 sleep 3s · 读 heartbeat.jsonl 确认真活着
  - 绝不启动两个 daemon · 避免兄弟通讯被双写

停机:
  - 一键熄火（优雅）: New-Item data\control\guardian_off.flag
  - 强制杀: powershell -File scripts\guardian\stop_guardian_windows.ps1
#>

param(
    [switch]$LowPower,
    [switch]$Force,
    [switch]$DryRun,
    # ADR-0138 C5: verify 模式分支
    [ValidateSet('start', 'verify')]
    [string]$Mode = 'start'
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Set-Location $repoRoot

$guardianDir = Join-Path $repoRoot 'data\guardian'
if (-not (Test-Path $guardianDir)) { New-Item -ItemType Directory -Path $guardianDir -Force | Out-Null }

$pidFile = Join-Path $guardianDir 'guardian.pid'
$stdoutLog = Join-Path $guardianDir 'daemon_stdout.log'
$stderrLog = Join-Path $guardianDir 'daemon_stderr.log'
$offFlag = Join-Path $repoRoot 'data\control\guardian_off.flag'

# 让后台 pythonw 继承与主服务一致的存储根/API 配置中心环境。
# 只加载键值，不打印值；已存在的进程环境优先，避免覆盖人工注入。
$envFile = Join-Path $repoRoot '.env.development'
if (Test-Path $envFile) {
    Get-Content $envFile | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith('#') -or -not $line.Contains('=')) { return }
        $parts = $line.Split('=', 2)
        $name = $parts[0].Trim()
        $value = $parts[1].Trim().Trim('"').Trim("'")
        if ($name -and -not [Environment]::GetEnvironmentVariable($name, 'Process')) {
            [Environment]::SetEnvironmentVariable($name, $value, 'Process')
        }
    }
    Write-Host "[guardian] loaded env file: .env.development (values hidden)" -ForegroundColor Gray
}

# Master-off check first
if (Test-Path $offFlag) {
    Write-Host "[guardian] off flag present: $offFlag · 请先 Remove-Item 再启动" -ForegroundColor Yellow
    exit 1
}

function Test-GuardianAlive {
    if (-not (Test-Path $pidFile)) { return $false }
    $pidVal = (Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1) -as [int]
    if (-not $pidVal) { return $false }
    try {
        $proc = Get-Process -Id $pidVal -ErrorAction Stop
        if ($proc.ProcessName -like 'python*') { return $pidVal }
    } catch {}
    return $false
}

# ADR-0138 C5: verify 模式分支（必须在 Test-GuardianAlive 函数定义之后）
if ($Mode -eq 'verify') {
    $hbFile = Join-Path $guardianDir 'heartbeat.jsonl'
    $emergencyDir = Join-Path $repoRoot 'data\_emergency'

    # 检查 guardian.pid 以及进程存活
    $alivePid = Test-GuardianAlive
    if (-not $alivePid) {
        Write-Host "[guardian-verify] Guardian PID not alive, respawning..." -ForegroundColor Yellow
        Remove-Item $pidFile -ErrorAction SilentlyContinue
        # Re-invoke without -Mode (defaults to 'start') to avoid recursion
        $relaunchArgs = @()
        if ($LowPower) { $relaunchArgs += '-LowPower' }
        & $PSCommandPath @relaunchArgs
        exit 0
    }

    # 检查 heartbeat 活性
    if (Test-Path $hbFile) {
        $lastHb = Get-Item $hbFile
        $ageMin = ((Get-Date) - $lastHb.LastWriteTime).TotalMinutes
        if ($ageMin -gt 5) {
            Write-Host "[guardian-verify] Heartbeat stale ($([math]::Round($ageMin,1)) min), respawning..." -ForegroundColor Yellow
            try { Stop-Process -Id $alivePid -Force -ErrorAction Stop } catch {}
            Start-Sleep -Seconds 1
            Remove-Item $pidFile -ErrorAction SilentlyContinue
            $relaunchArgs = @()
            if ($LowPower) { $relaunchArgs += '-LowPower' }
            & $PSCommandPath @relaunchArgs
            exit 0
        }
    }

    # 检查 emergency log
    $emergencyLogs = Get-ChildItem -Path $emergencyDir -Filter "guardian_*.log" -ErrorAction SilentlyContinue
    if ($emergencyLogs) {
        Write-Host "[guardian-verify] Emergency logs found: $($emergencyLogs.Count) file(s)" -ForegroundColor Yellow
        foreach ($el in $emergencyLogs) {
            Write-Host "    -> $($el.Name) ($($el.LastWriteTime))" -ForegroundColor Yellow
        }
    }

    Write-Host "[guardian-verify] Guardian alive PID=$alivePid, heartbeat OK" -ForegroundColor Green
    exit 0
}

$existing = Test-GuardianAlive
if ($existing) {
    if ($Force) {
        Write-Host "[guardian] -Force · killing existing PID $existing" -ForegroundColor Yellow
        try { Stop-Process -Id $existing -Force -ErrorAction Stop } catch {}
        Start-Sleep -Seconds 1
        Remove-Item $pidFile -ErrorAction SilentlyContinue
    } else {
        Write-Host "[guardian] 已有活进程 PID=$existing · 不重复启动" -ForegroundColor Yellow
        Write-Host "        用 -Force 强制替换 · 或 stop_guardian_windows.ps1 先停" -ForegroundColor Gray
        exit 2
    }
}

# Locate pythonw.exe
$pythonwPath = (Get-Command pythonw -ErrorAction SilentlyContinue).Source
if (-not $pythonwPath) {
    $pyPath = (Get-Command python -ErrorAction SilentlyContinue).Source
    if ($pyPath) {
        $pythonwCandidate = Join-Path (Split-Path $pyPath -Parent) 'pythonw.exe'
        if (Test-Path $pythonwCandidate) { $pythonwPath = $pythonwCandidate }
    }
}
if (-not $pythonwPath) {
    Write-Host "[guardian] 找不到 pythonw.exe · 请先装好 Python 并加入 PATH" -ForegroundColor Red
    exit 3
}

$loopScript = Join-Path $repoRoot 'scripts\guardian\guardian_loop.py'
if (-not (Test-Path $loopScript)) {
    Write-Host "[guardian] 找不到 $loopScript" -ForegroundColor Red
    exit 4
}

$argsList = @('--continuous')
if ($LowPower) { $argsList += '--low-power' }

Write-Host "[guardian] pythonw : $pythonwPath"
Write-Host "[guardian] script  : $loopScript"
Write-Host "[guardian] args    : $($argsList -join ' ')"
Write-Host "[guardian] logs    : $stdoutLog (stdout) · $stderrLog (stderr)"

if ($DryRun) {
    Write-Host "[guardian] DRY RUN · 不真启动"
    exit 0
}

$env:PYTHONUTF8 = '1'

$proc = Start-Process `
    -FilePath $pythonwPath `
    -ArgumentList (@($loopScript) + $argsList) `
    -WorkingDirectory $repoRoot `
    -RedirectStandardOutput $stdoutLog `
    -RedirectStandardError $stderrLog `
    -WindowStyle Hidden `
    -PassThru

if (-not $proc) {
    Write-Host "[guardian] Start-Process 失败" -ForegroundColor Red
    exit 5
}

Set-Content -Path $pidFile -Value $proc.Id -Encoding ASCII
Write-Host "[guardian] started · PID=$($proc.Id) · pid_file=$pidFile" -ForegroundColor Green

Start-Sleep -Seconds 3

if (-not (Get-Process -Id $proc.Id -ErrorAction SilentlyContinue)) {
    Write-Host "[guardian] WARN: 进程已退出 · 看 stderr:" -ForegroundColor Yellow
    Get-Content $stderrLog -Tail 20 -ErrorAction SilentlyContinue
    exit 6
}

$hb = Join-Path $guardianDir 'heartbeat.jsonl'
if (Test-Path $hb) {
    $lastLine = Get-Content $hb -Tail 1 -ErrorAction SilentlyContinue
    if ($lastLine) {
        Write-Host "[guardian] last heartbeat: $($lastLine.Substring(0, [Math]::Min(200, $lastLine.Length)))" -ForegroundColor Gray
    }
}

Write-Host "[guardian] 24h 执夜已启动 · 熄火: New-Item $offFlag" -ForegroundColor Green
