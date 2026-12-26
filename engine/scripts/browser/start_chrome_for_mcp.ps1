# 为 Cursor「chrome-devtools-session-*」MCP 启动带远程调试端口的 Chrome。
# 前置：本仓库 .cursor/mcp.json 中 session-a=9223 … session-h=9230 与下方端口一致。
#
# 常见误解：
# - 业务页地址是 http://localhost:8001/dispatch（人审调度台），端口 8001。
# - MCP 的 --browser-url 指向的是 Chrome DevTools Protocol（CDP），端口 9223–9230，与 8001 无关。
# - 未用 --remote-debugging-port 启动的「普通 Chrome」不会在 9223 监听 → MCP 报 Could not connect to Chrome。
#
# 用法（session-a，与 MCP chrome-devtools-session-a 对齐）：
#   .\scripts\browser\start_chrome_for_mcp.ps1
#   .\scripts\browser\start_chrome_for_mcp.ps1 -Slot b -StartUrl "http://localhost:8001/dispatch"

param(
    [ValidateSet('a', 'b', 'c', 'd', 'e', 'f', 'g', 'h')]
    [string]$Slot = 'a',

    [string]$StartUrl = 'http://localhost:8001/dispatch'
)

$ErrorActionPreference = 'Stop'
$offset = [int][char][string]$Slot[0] - [int][char]'a'
$port = 9223 + $offset
$sessionName = "mcp-slot-$Slot"

& "$PSScriptRoot\start_chrome_debug_session.ps1" `
    -SessionName $sessionName `
    -Port $port `
    -StartUrl $StartUrl
