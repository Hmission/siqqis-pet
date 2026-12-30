---
description: "浏览器 MCP 槽位治理薄规则 · 触发词加载 · 调用 mcp_chrome-devtools-session-* 前必须持 lease。触发词：chrome-devtools / mcp_chrome-devtools-session / 浏览器调试 / 浏览器截图 / 控制台日志 / 页面调试 / browser debug / 浏览器 MCP / lease / 浏览器槽位 / acquire slot / browser_session_orchestrator"
alwaysApply: false
version: "1.2"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.2.0 -->
<!-- W9 修订（2026-06-04）：新增 DWS_WINDOW_TOKEN 跨窗口隔离层。gate 生成唯一 window_token → pool 存储 → hook 校验。
     封堵「同 DWS_SESSION 不同窗口抢进程」的最后一个竞态路径。详见 ADR-0188。 -->
<!-- D-FORMAT:v3 -->
<!-- 关联 SSOT: docs/sop/BROWSER_MCP_LEASE_SOP.md v0.5+ · ADR-0052 §修订 -->
<!-- 详细 SOP: .qoder/rules/browser-debug.md（alwaysApply:false，触发词加载完整契约） -->
<!-- W7 修订（2026-05-06，用户自反思）：撤回 alwaysApply: true。理由——
     调用 mcp_chrome-devtools-session-* 时由 W4 INSTRUCTIONS.md / serverUseInstructions
     在工具列表里自动按需注入 + W3 preToolUse hook 协议层硬拦截 + W2 gate.browser_lease
     字段开口自检，三层已覆盖"调用前/调用瞬间/自检"，本规则始终装载是 token 反模式；
     按需触发（关键词命中时漏斗到此）才是最佳实践。 -->

§TRIGGER: 调用任意 mcp_chrome-devtools-session-* 工具前 ∨ 出现关键词（见 description）

§CONTEXT{
 工具集: 8 个独立 MCP server (chrome-devtools-session-a~h) | 端口 9223-9230 | 独立 user-data-dir
 主权: 每槽位 owner_session + window_token 双因子绑定 | TTL 300s | 心跳保活 | reap 兜底
 隔离: W9 DWS_WINDOW_TOKEN — gate 生成唯一窗口令牌 → pool 存储 → hook 校验 mismatch → deny
 SSOT: scripts/browser/browser_session_pool.py + browser_session_orchestrator.py + config/browser_session_pool.json
 装载策略: alwaysApply=false · 四层硬化（W2 gate / W3 hook / W4 server 自描述 / W9 window_token）已是真正的"按需提醒"层
}

§LAW{
 ¬hard_code(session_alias) → must read from begin/ensure 返回 mcp_server
 ¬持(lease) → must Shell(`python scripts/browser/browser_session_orchestrator.py begin --purpose <x>`) → 用返回 mcp_server 调工具
 跨 owner_session 通过 reap 间接抢夺 → 已防（W8 reap(owner_session)限同主）
 跨 window_token 调用已持有槽位 → 已防（W9 hook 校验 window_token mismatch → deny）
 跨 owner_session 夺取 idle slot → pool 无防（slot idle 后任何 owner 可 acquire · 此属正常竞态）
 长任务(>4min) → must heartbeat | 收尾 → must cleanup-plan + end --release-slot
}

§REDLINE{
 未持 lease 直调 mcp_chrome-devtools-session-* ≡ 违规 | W3 hook 协议层 deny
 hard_code "session-a/b/c..." 字面量 ≡ 违规 | grep mcp_chrome-devtools-session-[a-h]_ 无 begin 前文 → 标红
 多窗口共享 DWS_SESSION → 违反 multi_window_independent | gate 未绑定 DWS_SESSION 时 acquire 必拒
 window_token mismatch 调用 ≡ 违规 | W9 hook 校验 DWS_WINDOW_TOKEN 不匹配 → deny（向后兼容：旧 lease 无 token 时放行）
}

§ENTRY{
 自检序: gate.browser_lease 字段 → null/stale → orchestrator.begin → 用返回 mcp_server | healthy → 复用
 详细 SOP: .qoder/rules/browser-debug.md §CONCURRENT/§SESSION_POOL（关键词「浏览器调试/截图/控制台」触发）
 操作 SOP: docs/sop/BROWSER_MCP_LEASE_SOP.md §四 SOP 仪式
 决策档: docs/adr/ADR-0052-browser-mcp-lease-hardening.md
}

§RECOVERY{
 acquire 报 slot_not_idle 但无人持 → Shell(`python scripts/browser/browser_session_pool.py reap`) 再 begin
 hook deny 但确信持有 → Shell(`python scripts/browser/browser_session_pool.py status`) 自检 → release 重 begin
 9223-9230 端口未启 Chrome → Shell(`scripts/browser/start_chrome_for_mcp.ps1`)
}

§REF: governance-core.md §SESSION（DWS_SESSION 多窗独立）| browser-debug.md（详细 SOP）| docs/sop/BROWSER_MCP_LEASE_SOP.md（操作）| docs/adr/ADR-0052_BROWSER_MCP_LEASE_HARDENING.md（决策）| docs/adr/ADR-0188_BROWSER_MCP_CROSS_WINDOW_ISOLATION.md（window_token 隔离决策）
