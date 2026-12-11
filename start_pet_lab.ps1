$root = Split-Path -Parent $MyInvocation.MyCommand.Path
# LAB 模式：挂上工坊/皮肤调试接口。
# 按产品升级方案 §6-2，PET_LAB 不该充当"能力开关"，应改由 scripts/doctor.mjs 检测；
# 迁移阶段保留，等 doctor 落地后改为 --lab 参数。
$env:PET_LAB = "1"
Remove-Item Env:PET_DEV -ErrorAction SilentlyContinue
# 同 start_pet.ps1：不清掉会让 electron 退化成 node，main.js 直接崩。
Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue

$electron = Join-Path $root "node_modules\electron\dist\electron.exe"
if (-not (Test-Path $electron)) {
  Write-Error "未安装依赖，请先运行：npm install"
  exit 1
}

$index = Join-Path $root "apps\pet\public\petpacks\index.json"
if (-not (Test-Path $index)) {
  Write-Host "提示：尚未同步形象包，启动后会显示引导页。" -ForegroundColor Yellow
  Write-Host "      运行：npm run sync-assets"
}

Start-Process -FilePath $electron -ArgumentList "." -WorkingDirectory $root
Start-Sleep -Milliseconds 1500
Get-Process | Where-Object { $_.MainWindowTitle -eq "siqqis pet spike" } | Select-Object Id, MainWindowTitle | ConvertTo-Json -Compress