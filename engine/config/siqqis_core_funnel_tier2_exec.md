# SIQQIS_CORE 漏斗记忆 Tier 2 — 执行规则 + 元规则 + 任务门

> **加载方式**: funnel-enforce-guard hook 在检测到 Read/Write/Edit/Bash 工具时注入  
> **所属**: AGENTS.md 漏斗分层 · Tier 2（中层，按需加载）  
> **上层**: AGENTS.md §0-§3, §4.1, §6（Tier 1，始终注入）  
> **下层**: `config/siqqis_core_funnel_tier3_guards.md`（Tier 3，特定触发）

---

## 执行规则（用到才 Read，单次 ≤200 行）

debug→`debug-recon.mdc` | 开发→`dev-norms+code-hygiene` | TDD→`tdd-discipline` | Git→`git-workflow+git-governance`
UI→`ui-design-collab+perf-web-frontend` | 引擎→`engine-definition+pipeline-engine-resume` | 元规则→`meta-rule-core`
浏览器→`browser-mcp-lease+screenshot-text-model-guard` | nginx→`nginx-restart-discipline` | 服务→`skills/service-restart`

## 问谱优先协议（洋葱图谱=内脑 42K+节点，唯一知识引擎）

**铁律**: 任何代码定位/文档查找/关系查询，先问谱，谱不到再降级。宁写查询工具，不写 Grep。
- 入口: `from scripts.search.kg_wenpu import Wenpu` → `Wenpu.find/who_calls/impact/blast/ask`
- 降级链: Wenpu → Grep → Glob → Read
- 硬阻断: `.qoder/hooks/tool-sequence-combined.py` PreToolUse(Bash/Grep/Glob/Read) 未走问谱→exit 2
- 配额事前阻断: `.qoder/hooks/search-depth-precheck.py` PreToolUse(Task/Grep/Glob/SearchCodebase/WebSearch) → HB1-HB5 真拦（ADR-0383 C2）
- 【ADR-0383 口径修正】旧版本行指向 `tool-sequence-guard.py`，那是个 5 行 `sys.exit(0)` 占位桩（已删），真正承担问谱硬阻断的一直是 `tool-sequence-combined.py`
- 详情: `.cursor/rules/kg-wenpu-protocol.mdc` | SSOT: `docs/platform/793_WENPU_AGENT_NAVIGATION_SSOT.md`

## 元规则

- M0: `max(可演化性) > max(完成率)`
- 优先级: 可演化性 > 正确性 > 稳定性 > 成本 > 速度
- 铁律: 每轮 1 目标 ∧ 结论须有证据 ∧ 修根因不修症状 ∧ 高风险须有回滚方案 ∧ 不可逆问大王
- 红线: 无证据决策 / 症状当根因 / 高风险无回滚 / 丢选择给大王 / 无证据自降

## 任务三道门

- **start**: 目标唯一 + 成功标准可量化 + 边界声明 + 模糊度 ≤0.2
- **exec**: 行动须有证据 + 变更 ⊆ 根因范围 + 高风险触发回滚
- **closure**: 正确性通过 + 回归通过 + 复杂度未爆炸 + 决策已记录
