param(
    [Parameter(Mandatory = $false)]
    [string]$Message = "",

    [Parameter(Mandatory = $false)]
    [string]$MessageFile = "",

    [switch]$NoStage,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $RepoRoot

if (-not $NoStage) {
    if ($DryRun) {
        python "scripts\governance\stage_allowed_checkpoint.py" --dry-run
    } else {
        python "scripts\governance\stage_allowed_checkpoint.py"
    }
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

git diff --cached --quiet
if ($LASTEXITCODE -eq 0) {
    Write-Host "[commit_with_message] No staged commit-eligible changes."
    exit 0
}

if ($MessageFile -ne "") {
    $ResolvedMessageFile = (Resolve-Path $MessageFile).Path
    $CommitMessage = Get-Content -Raw -Encoding UTF8 $ResolvedMessageFile
} elseif ($Message -ne "") {
    $CommitMessage = $Message
} else {
    Write-Error "Provide -Message or -MessageFile."
    exit 2
}

$GitDir = (git rev-parse --git-dir).Trim()
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$TempMessage = Join-Path $GitDir "CURSOR_COMMIT_MSG.txt"
Set-Content -Path $TempMessage -Value $CommitMessage -Encoding UTF8

if ($DryRun) {
    Write-Host "[commit_with_message] Dry run. Message file prepared at $TempMessage"
    git diff --cached --stat
    $DiffExit = $LASTEXITCODE
    if (Test-Path $TempMessage) {
        Remove-Item $TempMessage -Force
    }
    exit $DiffExit
}

git commit -F $TempMessage
$CommitExit = $LASTEXITCODE
if (Test-Path $TempMessage) {
    Remove-Item $TempMessage -Force
}
exit $CommitExit
