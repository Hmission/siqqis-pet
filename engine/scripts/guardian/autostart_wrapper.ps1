<#
SIQQIS_CORE Guardian · 人工补起薄壳 v0.4（ADR-0401 W3）

开机自启已收敛到单一产道：HKCU Run\SIQQIS_Boot → scripts/ops/siqqis_core_boot.py autostart，
Guardian 作为 ORDER 末位（pg → daemon → admin → guardian）由同一入口无头派生
（pythonw + CREATE_NO_WINDOW），故本文件不再是开机路径，只留作人工补起/停机抓手。
命令/环境/日志/pid 文件的真源在 siqqis_core_boot.py 的 SPECS，本文件不自带第二份。

用法:
  powershell -ExecutionPolicy Bypass -File scripts\guardian\autostart_wrapper.ps1
  powershell -ExecutionPolicy Bypass -File scripts\guardian\autostart_wrapper.ps1 -Stop

历史教训（保留防重犯，细节见 ADR-0387 §四 / ADR-0401 W3）:
  v0.1 Start-Transcript 与 Out-File 争同一个 autostart_bootstrap.log → 自锁 →
       内层 start 脚本根本没跑，而 wrapper 无条件 exit 0 → 任务面记成功，Guardian 空转两天。
  v0.2 修自锁后改用 `& powershell ... | Out-File` 搬日志 → guardian(pythonw) 继承了内层
       powershell 的 stdout 句柄 → 管道尾不关闭 → wrapper 永久挂死，任务停在 0x41301(running)
       并吃掉后续每一次触发。
  v0.3 内层改 Start-Process 重定向到文件（文件不是管道）+ 产物面验收 + 实退出码。
  v0.4 产道收敛：本文件降薄壳；SIQQIS_Guardian 的 logon 计划任务已 Export XML 留痕后注销。
       优雅熄火仍可用 data\control\guardian_off.flag（人工路径，本薄壳不自动写，
       以免连带抑制 daemon 互保）。
#>
param([switch]$Stop)

$ErrorActionPreference = 'Continue'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Set-Location $repoRoot
$py = 'C:\Program Files\Python312\python.exe'

if ($Stop) {
    & $py 'scripts\ops\siqqis_core_boot.py' stop --only guardian
} else {
    & $py 'scripts\ops\siqqis_core_boot.py' start --only guardian
}
exit $LASTEXITCODE
