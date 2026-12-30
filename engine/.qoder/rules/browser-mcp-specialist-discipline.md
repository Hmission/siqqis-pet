---
description: "专工浏览器 MCP 强制契约。调 mcp_chrome-devtools-session-* 前必须先 begin 拿 lease，用返回的 mcp_server，用完 end 释放。· alwaysApply已移除以减少非浏览器轮的上下文浪涌"
alwaysApply: false
version: "1.1"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.1.0 -->
<!-- D-FORMAT:v3 -->
<!-- SSOT: docs/sop/BROWSER_MCP_LEASE_SOP.md · ADR-0052 -->

§IDA: 专工浏览器 MCP 强制契约

§TRIGGER: 本轮任务需调用 mcp_chrome-devtools-session-*_* 任一种工具

§LAW{
 1. 先 `python scripts/browser/browser_session_orchestrator.py begin --purpose "<目的>"` 拿 lease，再调工具
 2. 用 begin 返回的 `mcp_server` 决定调哪个 MCP server（禁 hard-code session-a/b/c...）
 3. 任务结束前：`cleanup-plan --lease-id <id>` → 关页 → `end --lease-id <id> --release-slot`
 4. 多窗口并行时每窗口 DWS_SESSION 必须不同（governance-core §SESSION）
 5. begin 返回 `no_idle_browser_slot` → 8 槽全占，报告用户
}

§REDLINE{
 未 begin 直接调 mcp_chrome-devtools-session-* ≡ 违规
 hard-code session 别名 ≡ 违规
 不回收 lease 导致 slot 锁定 TTL=300s ≡ 违规
}
