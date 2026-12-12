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

# ── 只认这个可执行文件（不管命令行是相对路径还是绝对路径，ExecutablePath 一定是全路径）
function Get-PetProcesses {
  $exe = (Resolve-Path $electron).Path
  @(Get-CimInstance Win32_Process -Filter "Name='electron.exe'" -ErrorAction Stop |
    Where-Object { $_.ExecutablePath -and ($_.ExecutablePath -ieq $exe) })
}

if (-not $StartOnly) {
$before = Get-PetProcesses
Say ("  当前在跑：{0} 个进程" -f $before.Count) 'DarkGray'

if ($before.Count -gt 0) {
  # ① 先按主进程（命令行里没有 --type= 的那个）杀进程树
  $mains = @($before | Where-Object { $_.CommandLine -and ($_.CommandLine -notmatch '--type=') })
  foreach ($p in $mains) {
    Say ("+ 关闭 主进程 PID {0}" -f $p.ProcessId) 'DarkYellow'
    & taskkill /PID $p.ProcessId /T /F 2>&1 | Out-Null
  }

  # ② 等它真的死；超时则按同一路径补刀（处理主进程先退、子进程变孤儿的情况）
  $deadline = (Get-Date).AddSeconds(10)
  do {
    Start-Sleep -Milliseconds 200
    $rest = Get-PetProcesses
  } while ($rest.Count -gt 0 -and (Get-Date) -lt $deadline)

  if ($rest.Count -gt 0) {
    Say ("+ 还有 {0} 个残留，强制清理" -f $rest.Count) 'DarkYellow'
    foreach ($p in $rest) { & taskkill /PID $p.ProcessId /F 2>&1 | Out-Null }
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

# 关键：用 Win32_Process.Create 而不是 Start-Process。
#   Start-Process 起的子进程会挂在**调用者的控制台**上，关掉启动器窗口时 Windows 会给整个
#   控制台组发 CTRL_CLOSE_EVENT，electron 跟着退 —— 就是「关了 cmd 服务就掉了」。
#   Win32_Process.Create 出来的进程与调用者没有控制台归属，关窗、注销启动器都不影响它。
$created = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
  CommandLine      = ('"{0}" .' -f $electron)
  CurrentDirectory = $root
}
if (-not $created -or $created.ReturnValue -ne 0) {
  Write-Host ("[ERROR] 启动失败：Win32_Process.Create 返回 {0}" -f ($created.ReturnValue)) -ForegroundColor Red
  exit 1
}
$launchedPid = [int]$created.ProcessId
Start-Sleep -Milliseconds 1800

$after = Get-PetProcesses
if (-not $after -or $after.Count -eq 0) {
  Write-Host "[ERROR] 进程没起来（electron 可能启动即退）。" -ForegroundColor Red
  Write-Host "        手动跑一次看报错： `"$electron`" ." -ForegroundColor Yellow
  exit 1
}

Say ("  已启动：PID {0}，共 {1} 个进程（已脱离控制台，关掉这个窗口也不会退）" -f $launchedPid, $after.Count) 'Green'
Say "  托盘里有图标：右键可显示/隐藏、退出。" 'DarkGray'
exit 0