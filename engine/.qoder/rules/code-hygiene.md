---
description: "代码卫生：禁止复制粘贴、全局侦察、公共函数。写代码/修bug时必读。"
alwaysApply: false
version: "1.1"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER: 写代码∨新增功能∨修bug∨重构 → 必须遵守
§BACKGROUND: 2026-02-09教训—过滤逻辑复制6处,改1处漏5处→6轮debug循环

§1_NO_COPY_PASTE(强制){
 >3行逻辑×复制到另一处→抽公共函数
 公共函数→最合适模块(前端_core.js, 后端utils/或service)
 公共函数: 注释用途+调用者列表
 反面: 6处各写20行→改一处漏五处 | 正面: isMainCanvasNode()+6处调用→改一处全生效
}

§2_GLOBAL_RECON(bug强制){
 重复逻辑/共享概念时:
 1. project_search.py --caller <函数> 列调用点
 2. project_search.py --callee <函数> | --impact-code <函数> 看下游与扩散
 3. Grep: 仅字符串常量/动态调用/索引未覆盖
 4. 一次全改 ∧ ¬只改一处
 清单: 已搜所有相关文件 ∧ 已列所有同类逻辑位置 ∧ 优先project_search ∧ 所有位置统一修改 ∧ 重复逻辑已抽公共
}

§3_CONSTANTS(强制){
 枚举/类别/配置→集中定义 ∧ ¬多处硬编码
 前端→_core.js或常量文件 | 后端→utils/constants.py或模块顶部
 // ✅ const SUB_CANVAS_CATEGORIES = ['atomic','agent_input',...];
 // ❌ if (cat==='atomic' || ...) 6处各写
}

§4_TEST_CLEANUP(强制){
 测试脚本创建的数据→teardown/finally必须删除
 pytest.fixture yield | request.addfinalizer
 工作流命名含test-前缀
 禁止测试数据残留生产表 | conftest.py session-scoped cleanup兜底
 新增perf/E2E PR→检查cleanup逻辑
}

§5_BIG_FILE_STRATEGY(快速迭代期){
 生效: 模块功能未闭环 | 审批: 2026-02-17用户批准
 block(>3000行): 冻结增长, 新增→同目录新建
 warn(2000-3000): 允许<50行增长, 头注释 // TECH-DEBT: 待模块闭环后拆分
 拆分触发: 用户宣布feature freeze
 治理: 继续报告但不阻断(block→warn降级)
 冻结: human_review/web_ui/static/css/dispatch.css (3097行)
 观察: api_node_executors.py (2221) | 前端见config/frontend_source_map.json
 路径SSOT: frontend_source_map.json为准 | lab_workflow_studio_*.js见legacy_retired
}

§5_BIG_FILE_HARD_CONSTRAINT(H2 fix · 2026-05-11 补丁){
 fix_anchor: code-hygiene.md §5_BIG_FILE_HARD_CONSTRAINT(本节)
 硬约束A: 文件超2000行 → governance_health_check 将在下轮巡检中登记 warn，需在 next sprint 内完成拆分规划
 硬约束B: 模块 manifest 的 self_describe 评分 ≤ 实际状态 — 若某模块 core_files 中有文件超2000行但 self_describe=5，视为声明漂移（pseudo-stability），治理巡检自动降格
 硬约束C: file_lines 检查的 fix_anchor → code-hygiene.md §5_BIG_FILE_STRATEGY + 各 */manifest.py known_pitfalls（不得写到 wave 文档或 retro）
 反面例子: agent_router_return_result_support.py=1260行 → 当前在观察区，next sprint 必须规划拆分
}

§REF: debug-recon.md | dev-norms.md | feature-fullstack-checklist.md | database-norms.md
