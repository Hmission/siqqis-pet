---
description: "浏览器实时调试(MCP)：读取浏览器页面DOM/CSS/控制台/网络请求/截图/性能分析。当涉及「看浏览器」「页面截图」「控制台日志」「网络请求」「DOM检查」「页面调试」「浏览器调试」「browser debug」「前端调试」时触发。"
alwaysApply: false
version: "1.1"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.1.0 -->
<!-- D-FORMAT:v3 -->
<!-- 关联 SSOT: docs/sop/BROWSER_MCP_LEASE_SOP.md · ADR-0052 · .qoder/rules/browser-mcp-lease.md(alwaysApply) -->
§TRIGGER: 看浏览器|页面截图|控制台日志|网络请求|DOM检查|页面调试|浏览器调试|browser debug|前端调试
§BOUNDARY{
 生效≡route(专工)∧browser_debug阶段 | 硅炁¬直接执行→route(专工)→本规则
}
§CAPABILITY{
 DOM/CSS|console_log|network_request|take_screenshot|take_snapshot|performance_trace|click/fill/navigate|多页面管理
}
§MCP_TOOLS{
 input: click,drag,fill,fill_form,handle_dialog,hover,press_key,upload_file
 nav: close_page,list_pages,navigate_page,new_page,select_page,wait_for
 sim: emulate,resize_page
 perf: performance_analyze_insight,performance_start_trace,performance_stop_trace
 net: get_network_request,list_network_requests
 debug: evaluate_script,get_console_message,list_console_messages,take_screenshot,take_snapshot
}
§SCENARIO{
  页面显示不对→take_screenshot→take_snapshot→分析DOM
  前端报错→list_console_messages→定位error
  API请求失败→list_network_requests→get_network_request
 性能慢→performance_start_trace→stop→analyze_insight
 需操作→click/fill/navigate_page
}
§UI_DOM_CSS_EVIDENCE(硬前置){
  适用: UI显示|样式|DOM|布局|滚动条|对齐|配色|hover/active|主题 等须浏览器侧验证的问题
  最小证据包(缺任一项→禁止先改样式/HTML/CSS 源文件):
  1. DOM: 挂载点(选择器或 snapshot 节点 ref)+父层级关系(一句话可复述)
  2. CSS: 声称命中的规则(选择器+片段)或 DevTools computed 关键键值
  3. 环境: UA/平台 + 视口宽度(响应式时必填)
  4. 视觉: 截图路径 `data/debug_snapshots/` 或 MCP `take_screenshot` 输出引用
  §PROHIBIT: 无上述包→改 `human_review/web_ui/**/*.html` 或 `**/static/css/**/*.css` 或等价样式层
  §PAIR: `debug-recon.md` §UI_BROWSER_GATE 与本节同判
}
§MCP_RECOVERY{
 不可用→¬静默降级API测试 | 序: 1执行 `python scripts/browser/browser_session_pool.py ensure` 2刷新MCP 3查远程调试端口 4仍不可用→汇报用户
 ⛔画布后期: 浏览器前端验证不可替代 | 纯API测试≡只验数据¬验渲染+连线+交互
}
§NOTE{
 MCP关闭→Shell启动浏览器测试 | 先 `scripts/browser/start_chrome_for_mcp.ps1`（CDP 9223，默认打开 http://localhost:8001/dispatch）| 业务端口8001≠调试端口9223
 截图/快照→data/debug_snapshots/ | 配置.cursor/mcp.json
}
§CONCURRENT{
 ¬共享同一chrome-devtools会话 | 必须 acquire→python scripts/browser/browser_session_orchestrator.py begin --purpose <x>→用返回 mcp_server 字段对应工具
 ¬hard_code session-a/b/c... 字面量 | 每次都从 begin 返回值取 mcp_server
 每通道→独立端口(9223-9230)∧独立--user-data-dir(8 槽 a-h) | list_pages/select_page/new_page≠并发隔离
 入口≡browser_session_pool.py + browser_session_orchestrator.py | 定期heartbeat | 结束→cleanup-plan→release
 多窗口→DWS_SESSION 必须每窗不同(governance-core §SESSION) | acquire 拒空 owner_session | acquire 同 slot 非 idle 拒
}

§HARD_GATE{
 W1: alwaysApply 薄规则 .qoder/rules/browser-mcp-lease.md 已上线（每轮装载）
 W2: gate/route 输出 browser_lease 字段（slot_id/lease_id/healthy/mcp_server/port/expires_in_s）→ 自检漏斗
 W3: Cursor pre_tool hook .cursor/hooks/browser-mcp-lease-guard.py 拦截 mcp_chrome-devtools-session-*_* → 未持 lease deny
 W4: SERVER_METADATA.json requires_lease:true + serverUseInstructions（sync_browser_mcp_pool.py 自动注入）
 软闭环→W1+W2 | 硬闭环→W3+W4 叠加
 详见 docs/sop/BROWSER_MCP_LEASE_SOP.md §三 + ADR-0052
}
§INPUT_ISOLATION{
 默认用户输入冻结 | 锁窗≡start_chrome_debug_session.ps1 | 协助→invoke_chrome_debug_assist_mode.ps1|assist-on.ps1
 协助结束→立即lock | assist-on.ps1/assist-off.ps1
}
§SESSION_POOL{
 入场自检→gate.browser_lease 字段（W2 后可见）：healthy=true 复用；null/stale 进 begin
 测试前→python scripts/browser/browser_session_orchestrator.py begin --purpose <purpose> [--target-url <url>]
 begin返回→只能用 `mcp_server` 字段对应的 mcp_chrome-devtools-session-X_* 工具；先看 `page_plan`；默认先 `list_pages`，能复用则 `select_page + navigate_page`，无必要不 `new_page`
 `new_page/select_page/navigate_page` 后→python scripts/browser/browser_session_orchestrator.py touch-page --lease-id <id> --page-id <pageId> [--url <url>] [--is-primary]
 长任务→python scripts/browser/browser_session_pool.py heartbeat --lease-id <id>（每 ≤4min 一次，TTL 300s）
 收尾前→python scripts/browser/browser_session_orchestrator.py sync-pages --lease-id <id> --pages-json <list_pages结果>
 结束/失败/中断→python scripts/browser/browser_session_orchestrator.py cleanup-plan --lease-id <id> ; 按返回 close_page_ids 清页 ; 再执行 python scripts/browser/browser_session_orchestrator.py end --lease-id <id> --release-slot
 查状态→python scripts/browser/browser_session_pool.py status
 僵尸→python scripts/browser/browser_session_pool.py reap 再申请
 复用固定slot_id + pageId | ¬无限累加新ID/新页
 完整 SOP→docs/sop/BROWSER_MCP_LEASE_SOP.md §四（仪式）+ §五（违规识别与回滚）+ §六（闭环度量）
 真浏览器冒烟: scripts/testing/playwright_agent_console_system_modalities.py
}
