# 在桌面创建「硅炁桌宠」快捷方式（指向仓库根的 PetLauncher.exe）。
# 重装仓库/删了快捷方式时重跑一次即可：powershell -ExecutionPolicy Bypass -File tools\launcher\create_shortcut.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$exe = Join-Path $root 'PetLauncher.exe'
if (-not (Test-Path $exe)) { throw "找不到 $exe（先跑 tools\launcher\build.cmd）" }

$ws = New-Object -ComObject WScript.Shell
$lnkPath = Join-Path ([Environment]::GetFolderPath('Desktop')) '硅炁桌宠.lnk'
$lnk = $ws.CreateShortcut($lnkPath)
$lnk.TargetPath = $exe
$lnk.WorkingDirectory = $root
$icon = Join-Path $root 'apps\pet\pet.ico'
if (Test-Path $icon) { $lnk.IconLocation = "$icon,0" }
$lnk.Description = '启动硅炁桌宠'
$lnk.Save()
Write-Host "已创建：$lnkPath"