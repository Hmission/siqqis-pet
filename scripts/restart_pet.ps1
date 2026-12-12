# Siqqis 桌宠 · 重启器（被 restart_pet.cmd 调用，也可直接 powershell -File 跑）
#
# 设计三条：
#   ① **只杀本仓的 electron**：按可执行文件绝对路径精确匹配（ExecutablePath -ieq 本仓 electron.exe），
#      绝不用 taskkill /IM electron.exe —— 那会把 DSH / IDE / 其它 Electron 应用一起带走。
#   ② **先杀主进程树，再收残余**：electron 有 gpu/renderer/utility 子进程，主进程 /T 杀掉后一般全清；
#      万一还有孤儿（主进程先退的情况），第二轮按同一路径补刀。
#   ③ **确认死了才拉新**：最多等 10 秒，还在就报错并退出 1（不假装成功）。
#
# 启动口径与 start_pet.cmd 对齐（清 ELECTRON_RUN_AS_NODE；工坊由能力接口决定），
# 所以「双击 start_pet.cmd」和「双击 restart_pet.cmd」拉起来的是同一个东西。

[CmdletBinding()]
param(
  [switch]$NoStart,    # 只关不开（排查用）
  [switch]$StartOnly,  # 只开不关（首次启动 / 托盘常驻）
  [switch]$Quiet       # 少说两句
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not $root) { $root = (Get-Location).Path }
$electron = Join-Path $root 'node_modules\electron\dist\electron.exe'

function Say($text, $color = 'Gray') {
  if (-not $Quiet) { Write-Host $text -ForegroundColor $color }
}

if (-not (Test-Path $electron)) {
  Write-Host "[ERROR] 找不到 electron：$electron" -ForegroundColor Red
  Write-Host "        先在本目录跑一次： npm install" -ForegroundColor Yellow
  exit 1
}

# ── 只认这个可执行文件（Get-Process 比 WMI 快一个数量级；这台机器 WMI 常被 hook 抢）
function Get-PetProcesses {
  $exe = (Resolve-Path $electron).Path
  @(Get-Process -Name electron -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and ($_.Path -ieq $exe) } |
    ForEach-Object { [pscustomobject]@{ ProcessId = $_.Id; Name = $_.ProcessName } })
}

if (-not $StartOnly) {
$before = Get-PetProcesses
Say ("  当前在跑：{0} 个进程" -f $before.Count) 'DarkGray'

if ($before.Count -gt 0) {
  # ① 直接按 PID 全部结束（主进程 + renderer 一起；先杀主会留孤儿）
  #    taskkill 走 cmd 并吞掉 stderr：主进程一杀，后面的子进程 PID 往往已经消失，
  #    taskkill 会报 "process not found"。直调时该 stderr 在 $ErrorActionPreference='Stop'
  #    下会变成终止错误，脚本中止（实测 rc=1 且没执行启动）——这就是历史偶发 rc=1 的根因。
  foreach ($p in $before) {
    Say ("+ 关闭 PID {0}" -f $p.ProcessId) 'DarkYellow'
    $null = cmd /c "taskkill /PID $($p.ProcessId) /T /F 1>nul 2>nul"
  }

  # ② 等它真的死；超时则按同一路径补刀（处理主进程先退、子进程变孤儿的情况）
  $deadline = (Get-Date).AddSeconds(10)
  do {
    Start-Sleep -Milliseconds 200
    $rest = Get-PetProcesses
  } while ($rest.Count -gt 0 -and (Get-Date) -lt $deadline)

  if ($rest.Count -gt 0) {
    Say ("+ 还有 {0} 个残留，强制清理" -f $rest.Count) 'DarkYellow'
    foreach ($p in $rest) { $null = cmd /c "taskkill /PID $($p.ProcessId) /F 1>nul 2>nul" }
    Start-Sleep -Milliseconds 600
    $rest = Get-PetProcesses
  }

  if ($rest.Count -gt 0) {
    Write-Host ("[ERROR] 关了 {0} 秒还有进程没退：{1}" -f 10, (($rest | ForEach-Object { $_.ProcessId }) -join ', ')) -ForegroundColor Red
    Write-Host "        可能卡在退出/弹了错误框，手动看一眼任务管理器再试。" -ForegroundColor Yellow
    exit 1
  }
  Say "  已关闭，进程干净" 'Green'
} else {
  Say "  没有在跑，直接启动" 'DarkGray'
}
}

if ($NoStart) {
  Say "  -NoStart：只关不开" 'DarkGray'
  exit 0
}

# -StartOnly 的幂等：已经在跑就别再起第二个（双击快捷方式不会开出第二只）
if ($StartOnly) {
  $running = Get-PetProcesses
  if ($running.Count -gt 0) {
    Say ("  已经在跑（{0} 个进程），不再重复启动" -f $running.Count) 'DarkGray'
    exit 0
  }
}

# ── 启动：口径与 start_pet.cmd 一致
#    ELECTRON_RUN_AS_NODE 必须清掉，否则 electron 退化成普通 node（app 为 undefined 直接崩）
Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
$env:PET_PORT = ''
Remove-Item Env:PET_PORT -ErrorAction SilentlyContinue

# 关键：用 `start` 拉起（不是 Start-Process）。
#   Start-Process 起的子进程会挂在调用者的控制台上，关掉启动器窗口 →
#   Windows 给控制台组发 CTRL_CLOSE_EVENT → electron 跟着退（"关了 cmd 服务就掉了"）。
#   `cmd /c start` 走 ShellExecute，新进程不继承启动器控制台；cmd 立刻退出。
#   为什么不用 Win32_Process.Create：这台机器 WMI 常被 hook 抢，实测会偶发阻塞 20s+。
# 用 ShellExecute（UseShellExecute=true）拉起：
#   - 立刻返回（不像 `cmd /c start` 那样把手柄继承给子进程、导致等待到超时）
#   - 不带控制台归属（不像 Start-Process，关掉启动器窗口不会把 electron 带走）
#   - 不碰 WMI（Win32_Process.Create 在这台机器上会被 hook 抢到 20s+）
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $electron
$psi.Arguments = '.'
$psi.WorkingDirectory = $root
$psi.UseShellExecute = $true
try {
  [System.Diagnostics.Process]::Start($psi) | Out-Null
} catch {
  Write-Host "[ERROR] 无法启动桌宠程序（electron 启动被拒绝）。" -ForegroundColor Red
  Write-Host ("        原因：{0}" -f $_.Exception.Message) -ForegroundColor Yellow
  Write-Host "        详细日志：logs\launcher.log；也可在仓库目录手动跑一次 npm start 看输出。" -ForegroundColor Yellow
  exit 1
}

# 等它真的起来：冷启动 + 机器忙时 1.8 秒不够（实测偶发 5~15 秒），
# 这里轮询到 20 秒，别因为"还没起来"就误报失败、弹一个吓人的错误框。
$after = @()
$deadline = (Get-Date).AddSeconds(20)
do {
  Start-Sleep -Milliseconds 400
  $after = @(Get-PetProcesses)
} while ($after.Count -eq 0 -and (Get-Date) -lt $deadline)

if (-not $after -or $after.Count -eq 0) {
  Write-Host "[ERROR] 进程没起来（electron 可能启动即退）。" -ForegroundColor Red
  Write-Host "        手动跑一次看报错： `"$electron`" ." -ForegroundColor Yellow
  exit 1
}

Say ("  已启动：PID {0}，共 {1} 个进程（已脱离控制台，关掉这个窗口也不会退）" -f ($after[0].ProcessId), $after.Count) 'Green'
Say "  托盘里有图标：右键可显示/隐藏、退出。" 'DarkGray'
exit 0