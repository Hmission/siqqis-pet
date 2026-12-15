# Build 硅炁桌宠.exe (UTF-8 with BOM: Windows PowerShell 5.1 needs BOM for non-ASCII literals).
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$out = Join-Path $root '硅炁桌宠.exe'
$icon = Join-Path $root 'apps\pet\pet.ico'
$src = Join-Path $PSScriptRoot 'PetLauncher.cs'
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path $csc)) { $csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe' }
if (-not (Test-Path $csc)) {
  Write-Host '[ERROR] csc.exe not found - .NET Framework 4.x is required.'
  exit 1
}
& $csc /nologo /codepage:65001 /target:winexe /optimize+ /platform:anycpu `
  /reference:System.Windows.Forms.dll `
  "/win32icon:$icon" `
  "/out:$out" "$src"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "Built: $out"
exit 0
