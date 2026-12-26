param(
    [Parameter(Mandatory = $true)]
    [string]$SessionName,

    [Parameter(Mandatory = $true)]
    [int]$Port,

    [string]$StartUrl = "about:blank",

    [string]$UserDataRoot = "$env:TEMP\OneTakeMVP\chrome-sessions",

    [bool]$LockWindow = $true
)

$ErrorActionPreference = "Stop"
. "$PSScriptRoot\browser_window_guard.ps1"

function Resolve-ChromePath {
    $candidates = @(
        "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
        "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
        "$env:LocalAppData\Google\Chrome\Application\chrome.exe"
    )

    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path $candidate)) {
            return $candidate
        }
    }

    throw "Chrome executable not found."
}

$chromePath = Resolve-ChromePath
$sessionDir = Join-Path $UserDataRoot $SessionName

New-Item -ItemType Directory -Force -Path $sessionDir | Out-Null

$args = @(
    "--remote-debugging-port=$Port",
    "--user-data-dir=$sessionDir",
    "--no-first-run",
    "--no-default-browser-check",
    "--new-window",
    $StartUrl
)

$process = Start-Process -FilePath $chromePath -ArgumentList $args -PassThru
$chromeProcId = Get-ChromeProcessIdByPort -Port $Port
$windowHandles = Wait-WindowHandles -ProcessId $chromeProcId

if ($LockWindow) {
    Set-ProcessWindowsInputEnabled -ProcessId $chromeProcId -Enabled $false
}

$state = Get-ChromeWindowStateByPort -Port $Port

$result = [ordered]@{
    session_name = $SessionName
    port = $Port
    user_data_dir = $sessionDir
    chrome_path = $chromePath
    pid = $chromeProcId
    launcher_pid = $process.Id
    browser_url = "http://127.0.0.1:$Port"
    window_handle = $state.window_handle
    window_handles = $state.window_handles
    input_enabled = $state.input_enabled
    locked_for_human_input = (-not $state.input_enabled)
}

$result | ConvertTo-Json -Depth 3
