$script:BrowserWindowGuardLoaded = $true

if (-not ("OneTakeMVP.BrowserWindowGuard" -as [type])) {
    Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;

namespace OneTakeMVP {
    public static class BrowserWindowGuard {
        public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

        [DllImport("user32.dll")]
        public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);

        [DllImport("user32.dll")]
        public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool IsWindowVisible(IntPtr hWnd);

        [DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

        [DllImport("user32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool EnableWindow(IntPtr hWnd, bool bEnable);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool IsWindowEnabled(IntPtr hWnd);
    }
}
"@
}

function Get-ChromeProcessIdByPort {
    param(
        [Parameter(Mandatory = $true)]
        [int]$Port,

        [int]$TimeoutSeconds = 15
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)

    while ((Get-Date) -lt $deadline) {
        $connections = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
        $procIds = @($connections | Select-Object -ExpandProperty OwningProcess -ErrorAction SilentlyContinue | Sort-Object -Unique)

        foreach ($procId in $procIds) {
            $process = Get-Process -Id $procId -ErrorAction SilentlyContinue
            if ($process -and $process.ProcessName -like "chrome*") {
                return $procId
            }
        }

        Start-Sleep -Milliseconds 250
    }

    throw "Timed out waiting for Chrome process to listen on port $Port."
}

function Get-WindowHandlesByProcessId {
    param(
        [Parameter(Mandatory = $true)]
        [int]$ProcessId
    )

    $script:matchedHandles = @()
    $callback = [OneTakeMVP.BrowserWindowGuard+EnumWindowsProc]{
        param([IntPtr]$hWnd, [IntPtr]$lParam)

        $procId = [uint32]0
        [OneTakeMVP.BrowserWindowGuard]::GetWindowThreadProcessId($hWnd, [ref]$procId) | Out-Null

        if ($procId -ne $ProcessId) {
            return $true
        }

        if (-not [OneTakeMVP.BrowserWindowGuard]::IsWindowVisible($hWnd)) {
            return $true
        }

        $titleBuilder = New-Object System.Text.StringBuilder 512
        [OneTakeMVP.BrowserWindowGuard]::GetWindowText($hWnd, $titleBuilder, $titleBuilder.Capacity) | Out-Null

        if ([string]::IsNullOrWhiteSpace($titleBuilder.ToString())) {
            return $true
        }

        $script:matchedHandles += $hWnd
        return $true
    }

    [OneTakeMVP.BrowserWindowGuard]::EnumWindows($callback, [IntPtr]::Zero) | Out-Null
    return @($script:matchedHandles)
}

function Wait-WindowHandles {
    param(
        [Parameter(Mandatory = $true)]
        [int]$ProcessId,

        [int]$TimeoutSeconds = 15
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)

    while ((Get-Date) -lt $deadline) {
        $handles = Get-WindowHandlesByProcessId -ProcessId $ProcessId
        if ($handles.Count -gt 0) {
            return @($handles)
        }

        Start-Sleep -Milliseconds 250
    }

    throw "Timed out waiting for Chrome visible windows for process $ProcessId."
}

function Set-WindowInputEnabled {
    param(
        [Parameter(Mandatory = $true)]
        [System.IntPtr]$WindowHandle,

        [Parameter(Mandatory = $true)]
        [bool]$Enabled
    )

    [OneTakeMVP.BrowserWindowGuard]::EnableWindow($WindowHandle, $Enabled) | Out-Null

    $actualEnabled = Get-WindowInputEnabled -WindowHandle $WindowHandle
    if ($actualEnabled -ne $Enabled) {
        throw "Failed to set window input state for handle $($WindowHandle.ToInt64())."
    }
}

function Set-ProcessWindowsInputEnabled {
    param(
        [Parameter(Mandatory = $true)]
        [int]$ProcessId,

        [Parameter(Mandatory = $true)]
        [bool]$Enabled
    )

    $handles = Wait-WindowHandles -ProcessId $ProcessId
    foreach ($windowHandle in $handles) {
        Set-WindowInputEnabled -WindowHandle $windowHandle -Enabled $Enabled
    }
}

function Get-WindowInputEnabled {
    param(
        [Parameter(Mandatory = $true)]
        [System.IntPtr]$WindowHandle
    )

    return [OneTakeMVP.BrowserWindowGuard]::IsWindowEnabled($WindowHandle)
}

function Get-ChromeWindowStateByPort {
    param(
        [Parameter(Mandatory = $true)]
        [int]$Port
    )

    $procId = Get-ChromeProcessIdByPort -Port $Port
    $windowHandles = Wait-WindowHandles -ProcessId $procId
    $process = Get-Process -Id $procId -ErrorAction Stop
    $handleStrings = @($windowHandles | ForEach-Object { $_.ToInt64().ToString() })
    $allEnabled = @($windowHandles | ForEach-Object { Get-WindowInputEnabled -WindowHandle $_ })

    [ordered]@{
        port = $Port
        pid = $procId
        process_name = $process.ProcessName
        window_handle = $handleStrings[0]
        window_handles = $handleStrings
        input_enabled = (-not ($allEnabled -contains $false))
    }
}
