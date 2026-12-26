<#
.SYNOPSIS
    Daemon 自检四件套 - commit 前必跑

.DESCRIPTION
    针对 ADR-0138 + ADR-0139 daemon robustness 契约，在 commit 含 daemon/helper
    或 specialist restart 路径改动前必须跑通四件事，机械化 daemon-robustness.mdc §LAW L3：

    1. PS Parser 静态语法检查（防 missing-function-before-call、缺括号等）
    2. python --smoke-test 入口（exit 0）
    3. PowerShell helper -Mode verify 干跑（exit 0，不破坏运行态）
    4. Specialist Restart Path Health（ADR-0139 C3 新增）：
       - port_service_map.json JSON 合法 + 必有字段
       - api/admin_service_router.py import 不报错
       - scripts/service/pid_registry.py import 不报错 + intent 协议四件套都存在

    用法：
        powershell -File scripts/governance/daemon_self_check.ps1

    退出码：
        0 全绿
        1 任一项失败 → 不应 commit

.NOTES
    立规背景：2026-05-23 commit 02354e94d 引入 2-tuple bug
                 + commit 2d2022b56 引入 PS function order bug
                 + commit XX (G1 死循环) 引入 broken pipe 自杀
              都因为「只测了 smoke-test，没测 verify-mode/specialist restart」
              导致问题流到生产 bat。立此自检脚本机械化拦截，不靠记忆。

    关联：
        - ADR-0138 daemon robustness hardening
        - ADR-0139 monitor self-protection + specialist restart guardrails
        - .cursor/rules/daemon-robustness.mdc §L3
#>

[CmdletBinding()]
param(
    [switch]$Detailed
)

$ErrorActionPreference = 'Continue'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Set-Location $repoRoot

$failures = @()

function Write-Section {
    param([string]$Title)
    Write-Host "`n=== $Title ===" -ForegroundColor Cyan
}

# === 1. PS Parser 静态语法检查 ===
Write-Section "1. PS Parser - daemon helper scripts"

$psFiles = @(
    'scripts/ops/lifecycle_monitor_helper.ps1',
    'scripts/guardian/start_guardian_windows.ps1'
)

foreach ($f in $psFiles) {
    if (-not (Test-Path $f)) {
        Write-Host "  [SKIP] $f not found" -ForegroundColor Yellow
        continue
    }
    $errs = $null
    $null = [System.Management.Automation.Language.Parser]::ParseFile(
        (Resolve-Path $f).Path, [ref]$null, [ref]$errs)
    if ($errs -and $errs.Count -gt 0) {
        Write-Host "  [FAIL] $f" -ForegroundColor Red
        $errs | ForEach-Object { Write-Host "    $($_.Message)" -ForegroundColor Red }
        $failures += "PS-Parser:$f"
    } else {
        Write-Host "  [OK] $f" -ForegroundColor Green
    }
}

# === 2. python --smoke-test 入口 ===
Write-Section "2. python --smoke-test entries"

$daemons = @(
    @{ name = 'lifecycle_monitor'; path = 'scripts/ops/service_lifecycle_monitor.py' },
    @{ name = 'guardian';          path = 'scripts/guardian/guardian_loop.py' }
)

foreach ($d in $daemons) {
    if (-not (Test-Path $d.path)) {
        Write-Host "  [SKIP] $($d.path) not found" -ForegroundColor Yellow
        continue
    }
    $out = & python -B $d.path --smoke-test 2>&1
    $ec = $LASTEXITCODE
    if ($ec -eq 0) {
        Write-Host "  [OK] $($d.name) smoke-test exit=0" -ForegroundColor Green
        if ($Detailed) { $out | Select-String '\[smoke-test\]' | ForEach-Object { Write-Host "      $_" } }
    } else {
        Write-Host "  [FAIL] $($d.name) smoke-test exit=$ec" -ForegroundColor Red
        $out | Select-Object -Last 5 | ForEach-Object { Write-Host "      $_" -ForegroundColor Red }
        $failures += "Smoke:$($d.name)"
    }
}

# === 3. PowerShell helper -Mode verify (runtime-safe; respawns dead daemons as side-effect) ===
Write-Section "3. PowerShell helper -Mode verify (runtime-safe)"

$helpers = @(
    @{ name = 'lifecycle_monitor_helper'; path = 'scripts/ops/lifecycle_monitor_helper.ps1' },
    @{ name = 'start_guardian_windows';   path = 'scripts/guardian/start_guardian_windows.ps1' }
)

foreach ($h in $helpers) {
    if (-not (Test-Path $h.path)) {
        Write-Host "  [SKIP] $($h.path) not found" -ForegroundColor Yellow
        continue
    }
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $h.path -Mode verify 2>&1
    $ec = $LASTEXITCODE
    if ($ec -eq 0) {
        Write-Host "  [OK] $($h.name) -Mode verify exit=0" -ForegroundColor Green
        if ($Detailed) { $out | Select-Object -Last 3 | ForEach-Object { Write-Host "      $_" } }
    } else {
        Write-Host "  [FAIL] $($h.name) -Mode verify exit=$ec" -ForegroundColor Red
        $out | Select-Object -Last 5 | ForEach-Object { Write-Host "      $_" -ForegroundColor Red }
        $failures += "Verify:$($h.name)"
    }
}

# === 4. Specialist Restart Path Health (ADR-0139 C3) ===
Write-Section "4. Specialist Restart Path Health (ADR-0139 C3)"

# 4a: port_service_map.json JSON 合法 + 必有字段
$portMapPath = 'data/port_service_map.json'
if (-not (Test-Path $portMapPath)) {
    Write-Host "  [FAIL] $portMapPath missing" -ForegroundColor Red
    $failures += "L4:port_service_map.missing"
} else {
    try {
        $portMap = Get-Content $portMapPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if (-not $portMap.services) {
            Write-Host "  [FAIL] $portMapPath has no 'services' key" -ForegroundColor Red
            $failures += "L4:port_service_map.no_services"
        } else {
            $svcCount = @($portMap.services.PSObject.Properties).Count
            $missingFields = @()
            foreach ($prop in $portMap.services.PSObject.Properties) {
                $svc = $prop.Value
                foreach ($needed in @('product_group', 'name', 'health')) {
                    if (-not $svc.$needed) {
                        $missingFields += "$($prop.Name).$needed"
                    }
                }
            }
            if ($missingFields.Count -gt 0) {
                Write-Host "  [FAIL] port_service_map missing required fields: $($missingFields -join ', ')" -ForegroundColor Red
                $failures += "L4:port_service_map.missing_fields"
            } else {
                Write-Host "  [OK] port_service_map.json valid ($svcCount services, all required fields present)" -ForegroundColor Green
            }
        }
    } catch {
        Write-Host "  [FAIL] port_service_map.json JSON invalid: $($_.Exception.Message)" -ForegroundColor Red
        $failures += "L4:port_service_map.json_invalid"
    }
}

# 4b: api/admin_service_router.py import 不报错
$adminRouterPath = 'api/admin_service_router.py'
if (-not (Test-Path $adminRouterPath)) {
    Write-Host "  [FAIL] $adminRouterPath missing" -ForegroundColor Red
    $failures += "L4:admin_service_router.missing"
} else {
    $out = & python -B -c "import sys; sys.path.insert(0, '.'); import api.admin_service_router as m; print('OK', m.__file__)" 2>&1
    $ec = $LASTEXITCODE
    if ($ec -eq 0) {
        Write-Host "  [OK] admin_service_router.py import clean" -ForegroundColor Green
        if ($Detailed) { Write-Host "      $out" }
    } else {
        Write-Host "  [FAIL] admin_service_router.py import error (exit=$ec)" -ForegroundColor Red
        $out | Select-Object -Last 5 | ForEach-Object { Write-Host "      $_" -ForegroundColor Red }
        $failures += "L4:admin_service_router.import_error"
    }
}

# 4c: scripts/service/pid_registry.py import 不报错 + intent 协议四件套都存在
$pidRegPath = 'scripts/service/pid_registry.py'
if (-not (Test-Path $pidRegPath)) {
    Write-Host "  [FAIL] $pidRegPath missing" -ForegroundColor Red
    $failures += "L4:pid_registry.missing"
} else {
    $intentChk = @"
import sys; sys.path.insert(0, '.')
from scripts.service import pid_registry as m
needed = ['write_intent', 'clear_intent', 'get_intent', 'is_intent_valid']
missing = [n for n in needed if not hasattr(m, n)]
if missing:
    print('MISSING:', ','.join(missing))
    sys.exit(2)
print('OK intent_protocol four pieces present')
"@
    $out = & python -B -c $intentChk 2>&1
    $ec = $LASTEXITCODE
    if ($ec -eq 0) {
        Write-Host "  [OK] pid_registry.py intent protocol (write/clear/get/is_valid)" -ForegroundColor Green
        if ($Detailed) { Write-Host "      $out" }
    } else {
        Write-Host "  [FAIL] pid_registry.py intent protocol incomplete (exit=$ec)" -ForegroundColor Red
        $out | Select-Object -Last 5 | ForEach-Object { Write-Host "      $_" -ForegroundColor Red }
        $failures += "L4:pid_registry.intent_protocol"
    }
}

# === 总结 ===
Write-Section "Summary"

if ($failures.Count -eq 0) {
    Write-Host "  [PASS] all 4 layers green - safe to commit" -ForegroundColor Green
    exit 0
} else {
    Write-Host "  [FAIL] $($failures.Count) failure(s):" -ForegroundColor Red
    $failures | ForEach-Object { Write-Host "    - $_" -ForegroundColor Red }
    Write-Host "`n  See ADR-0138 + ADR-0139 + .cursor/rules/daemon-robustness.mdc" -ForegroundColor Yellow
    exit 1
}
