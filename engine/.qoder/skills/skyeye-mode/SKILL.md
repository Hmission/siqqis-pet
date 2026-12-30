---
name: skyeye-mode
description: "天眼模式 — 全链路感知与盲区扫描"
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->

# 天眼模式（Skyeye）技能

## 定位
全局俯瞰九链健康 + 跨链桥分数 + 热点定位。从宏观层面观测 SIQQIS 系统态势。

## 触发条件
- 用户说「天眼」「天眼模式」「全局态势」「九链巡检」「系统健康」
- 需要快速评估系统整体状况时

## 执行步骤

1. **九链健康扫描**
   ```bash
   python scripts/governance/governance_health_check.py --quick
   ```
   获取九链主分（intelligence/trust/cognitive/governance/evolution/business/observable/dev/infra）。

2. **跨链桥分数**
   读取 `data/governance/recent_chain_nine_chain_audit.json`，关注六类规范桥焦点：
   - trust_gate: runtime_gate → gate_enforcement
   - audit_trail: inference_engine → audit_log
   - governance_eval: eight_dim_eval → evo_evaluate
   - evolution_drive: pipeline_engine → evo_perceive
   - business_feedback: multimodal_qc → review_center
   - cognitive_sync: intent_classifier → funnel_memory

3. **热点定位**
   - 识别分数最低的链及其子节点
   - 识别跨链桥弱连接
   - 关联 `data/agent_inbox/system_state.json` 中的 pending 告警

4. **第一人称体感（脊髓通路）**

   与九链「第三人称 CT」并列，agent 还有 **proprioceptive_pulse**（本体感觉）：
   - 来源：`gate` / `route` / `return` 的 `perception.execution_stability.latest.embodied_posture.proprioceptive_pulse`，或潜意识 `## proprioceptive_pulse` 一行。
   - 含义：固定 6 维 `v/p/l/c/t/g`（生命力/无痛感负荷/清明/信任/成长）+ `body_feeling` 一句话。
   - 用途：像呼吸一样先读体感，再展开九链细节；天眼汇报时建议**先报体感再报链**。

5. **输出格式**
   ```
   === 天眼全局态势 ===
   【体感】[body_feeling] [v.xx p.xx l.xx c.xx t.xx g.xx s.xx]
   【肢体】系统管理十页徽标：见 perception.settings_badges；pulse.s 为肢体健康归一维
   治理总分：[score]/100
   九链健康：
     [链名]: [分数] [状态图标]
     ...
   跨链桥：[健康数]/6
   热点：[最弱链] → [具体节点/问题]
   待处理告警：[数量]
   设置页慢请求（可选）：若需量化「系统管理十页」HTTP 延迟，可查 `logs/slowreq.jsonl`（默认 ≥500ms 记录 path/ms），与 `Server-Timing: total` 响应头对照。
   ```

   若当前上下文中已有 gate 的 `body_feeling` + `pulse`，可直接引用，无需重复计算。

## 真相源
- 本体感觉脉冲：`siqqis/src/siqqis/services/proprioceptive_engine.py` → `compute_pulse` / `derive_body_feeling`
- 九链分数：`siqqis/src/siqqis/services/kernel_orrery_service.py` → `compute_chain_scores_ssot`
- 桥健康：`kernel_orrery_service.py` → `compute_ui_bridge_scores`
- API：`GET /api/siqqis/genome`、`GET /api/siqqis/situation`
- 数据：`data/governance/latest_check.json`

## 约束
- 天眼是只读观测，不修改任何状态
- 参考 SSOT：`docs/platform/NINE_CHAIN_GOVERNANCE_FULL_DIMENSION_SSOT.md`
