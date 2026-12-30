# MCP 配置 SOP

## 1. SSOT 与生成

唯一真源：`engine/config/mcp_ssot.json#servers`（18 项：8 个 chrome-devtools 会话 + 10 个工具 server）。

```powershell
python engine/scripts/config/mcp_ssot_sync.py generate --root .
python engine/scripts/config/mcp_ssot_sync.py check --root .
```

- 生成：`<root>/.mcp.json` 与 `<root>/.qoder/mcp.json`（`{"mcpServers": {...}}`，剔除说明字段）。
- 生成物不入 git（根 `.mcp.json` / `.qoder/` 已 gitignore）；改 SSOT 后重新生成并 `check`。
- `install.py` 与 `scripts/hooks/sync_root_host_pack.py` 会自动调用生成。

## 2. 核对与排障

- `check` exit 1 表示缺失或与 SSOT 不一致：重跑 `generate`。
- 宿主未加载 MCP：确认打开的工作区根有 `.mcp.json`（或 `.qoder/mcp.json`），并重载宿主。
- 工具清单（面向专工的工具目录）与 MCP Server 清单是两份不同真源：`engine/config/mcp_servers.json`（工具目录） vs `engine/config/mcp_ssot.json`（MCP 服务器配置）。

## 3. 边界

- 不在仓库内写入任何 API Key / Token；环境变量按宿主自身机制配置。
- chrome-devtools 会话端口 9223–9230 属本机调试槽位，使用前确认端口归属，不抢占他人实例。
