<#
SIQQIS_CORE Guardian · Windows 任务计划开机自启安装器 v0.1（默认 DryRun）

目的:
  让 daemon 在 Windows 开机 / 用户登录后自动起
  · 不再需要每次手动 powershell start_guardian_windows.ps1
  · 仍然用 pythonw.exe · 后台隐藏 · 不占可见窗口
  · 崩了自动重启 (Windows Task 的 RestartOnFailure)

分级:
  DryRun (默认)   : 只打印 Register-ScheduledTask 会写入的 XML · 不真注册
  Install         : 真注册 TaskName=SIQQIS_Guardian · Trigger=AtLogon
  Uninstall       : 移除 TaskName=SIQQIS_Guardian
  Show            : 显示当前已注册的任务状态

权限:
  · 注册 per-user 任务不需要管理员权限
  · 但如果想开机即起 (Trigger=AtStartup) · 需管理员

本版默认用 AtLogon · per-user · 不要管理员
若要 AtStartup · 传 -AtStartup · 须管理员运行 PowerShell

熄火:
  · 即使任务已注册 · daemon 启动后仍遵守 data/control/guardian_off.flag
  · 所以"临时停一次"仍然只需 New-Item guardian_off.flag · 无需 uninstall

使用:
  # 先看 XML
  powershell -File scripts\guardian\install_autostart_task.ps1
  # 真注册 (per-user · 登录后自启)
  powershell -File scripts\guardian\install_autostart_task.ps1 -Install
  # 注册 (开机即启 · 需管理员运行)
  powershell -File scripts\guardian\install_autostart_task.ps1 -Install -AtStartup
  # 卸载
  powershell -File scripts\guardian\install_autostart_task.ps1 -Uninstall
  # 查看
  powershell -File scripts\guardian\install_autostart_task.ps1 -Show
#>

param(
    [switch]$Install,
    [switch]$Uninstall,
    [switch]$Show,
    [switch]$AtStartup,
    [string]$TaskName = "SIQQIS_Guardian"
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$startScript = Join-Path $repoRoot 'scripts\guardian\start_guardian_windows.ps1'
# task 实际触发的入口 · 由它做 transcript 重定向到 autostart_bootstrap.log
# 再转调 start_guardian_windows.ps1
$wrapperScript = Join-Path $repoRoot 'scripts\guardian\autostart_wrapper.ps1'
$bootstrapLog = Join-Path $repoRoot 'data\guardian\autostart_bootstrap.log'

if (-not (Test-Path $startScript)) {
    Write-Host "[install-autostart] ERROR: 找不到 $startScript" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path $wrapperScript)) {
    Write-Host "[install-autostart] ERROR: 找不到 $wrapperScript" -ForegroundColor Red
    Write-Host "        autostart 需要 wrapper 做 transcript 日志 · 无 wrapper 将失引导阶段排障面" -ForegroundColor Yellow
    exit 1
}

function Show-Task {
    $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $t) {
        Write-Host "[install-autostart] 未注册: $TaskName"
        return
    }
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host "[install-autostart] 已注册: $TaskName"
    Write-Host "  State        : $($t.State)"
    Write-Host "  LastRunTime  : $($info.LastRunTime)"
    Write-Host "  LastResult   : $($info.LastTaskResult)"
    Write-Host "  NextRunTime  : $($info.NextRunTime)"
    Write-Host "  Principal    : $($t.Principal.UserId)  ($($t.Principal.RunLevel))"
    Write-Host "  Triggers:"
    foreach ($tr in $t.Triggers) {
        Write-Host "    - $($tr.CimClass.CimClassName)  enabled=$($tr.Enabled)"
    }
    Write-Host "  Action:"
    foreach ($ac in $t.Actions) {
        Write-Host "    - $($ac.Execute) $($ac.Arguments)"
    }
}

if ($Uninstall) {
    $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($t) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "[install-autostart] 已移除: $TaskName" -ForegroundColor Green
    } else {
        Write-Host "[install-autostart] 无此任务: $TaskName"
    }
    exit 0
}

if ($Show) {
    Show-Task
    exit 0
}

# 构建 action · 调 wrapper 而非直接调 start · 让 wrapper 做 transcript
# 这样 task 引导阶段的 stdout/stderr 会落到 data/guardian/autostart_bootstrap.log
# daemon 本体 stdout/stderr 仍由 start_guardian 重定向到 daemon_stdout.log / daemon_stderr.log
$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-ExecutionPolicy Bypass -WindowStyle Hidden -NoProfile -File `"$wrapperScript`"" `
    -WorkingDirectory $repoRoot

# 构建 trigger
if ($AtStartup) {
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $triggerDesc = "AtStartup (需管理员)"
} else {
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User ([Environment]::UserName)
    $triggerDesc = "AtLogon:$([Environment]::UserName)"
}

# 构建 settings · 允许网络 · 失败重启
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 5) `
    -ExecutionTimeLimit ([TimeSpan]::Zero)   # 不限时

$principal = if ($AtStartup) {
    New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
} else {
    New-ScheduledTaskPrincipal -UserId ([Environment]::UserName) -LogonType Interactive -RunLevel Limited
}

if (-not $Install) {
    Write-Host "[install-autostart] DRY RUN · 下列任务将被注册 (传 -Install 才真执行):" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "  TaskName     : $TaskName"
    Write-Host "  Action       : powershell.exe -ExecutionPolicy Bypass -WindowStyle Hidden -NoProfile -File `"$wrapperScript`""
    Write-Host "  WorkingDir   : $repoRoot"
    Write-Host "  BootstrapLog : $bootstrapLog"
    Write-Host "  Trigger      : $triggerDesc"
    Write-Host "  Principal    : $($principal.UserId)  ($($principal.RunLevel))"
    Write-Host "  RestartCount : 3 · Interval 5min"
    Write-Host "  ExecTimeLimit: 不限 (0)"
    Write-Host ""
    Write-Host "[install-autostart] 链路: Task → autostart_wrapper.ps1 → start_guardian_windows.ps1 → pythonw guardian_loop.py"
    Write-Host "[install-autostart] 若要真注册 · 加 -Install · 若需要 AtStartup · 另加 -AtStartup (需管理员)"
    exit 0
}

# 真注册
try {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Host "[install-autostart] 同名任务已存在 · 先卸载再注册"
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $action `
        -Trigger $trigger `
        -Settings $settings `
        -Principal $principal `
        -Description "SIQQIS_CORE Kal 24h Guardian · 后台 pythonw 守护 · 熄火开关 data/control/guardian_off.flag" `
        | Out-Null
    Write-Host "[install-autostart] 注册成功: $TaskName" -ForegroundColor Green
    Show-Task
} catch {
    Write-Host "[install-autostart] 注册失败: $_" -ForegroundColor Red
    exit 2
}
