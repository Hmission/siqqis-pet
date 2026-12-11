$root = Split-Path -Parent $MyInvocation.MyCommand.Path
# 形象包不在这里写死：默认形象由 apps/pet/public/petpacks/index.json 的 default:true 决定。
Remove-Item Env:PET_LAB -ErrorAction SilentlyContinue
Remove-Item Env:PET_DEV -ErrorAction SilentlyContinue
# 必须清掉：一旦继承 ELECTRON_RUN_AS_NODE，electron 会退化成普通 node，
# main.js 里 `app` 为 undefined，直接抛 TypeError 静默退出（实测踩过）。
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