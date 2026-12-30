---
name: north-star
description: "北极星导航 — 任务锚点对齐与方向校准"
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->

# 北极星导航技能

## 定位
治理方向 + 主权秩序的统一投影。硅炁星图仅一颗视觉北极星，须接真实状态源。

## 触发条件
- 用户说「北极星」「治理方向」「主权状态」「星图」「总控态势」
- 需要判断系统整体健康方向时

## 执行步骤

1. **读取治理真相源**
   ```bash
   python scripts/governance/governance_health_check.py --quick
   ```
   读取 `data/governance/latest_check.json` 获取治理分数。

2. **读取主权真相源**
   ```bash
   python scripts/agent/agent_router.py status --verbose
   ```
   获取 session/activation 健康度、当前在岗专工。

3. **组合北极星判断**
   - 治理方向：governance_score + 失败项 + 711 成熟度趋势
   - 主权秩序：session 绑定状态 + activation 冲突检测 + 路由主权清晰度
   - 两维交叉：治理高+主权清=绿灯；任一维异常=北极星变色

4. **输出格式**
   ```
   北极星状态：[绿/黄/红]
   治理方向：[分数] [趋势↑↓→]
   主权秩序：[清晰/模糊/冲突]
   关键信号：[最紧要的1-2项]
   ```

## 真相源
- 治理：`data/governance/latest_check.json`、`data/governance/711_maturity_scores.json`
- 主权：`data/king_evolution/kernel_judgment.json`、router state
- 演化：`data/governance/governance_metrics_history.jsonl`

## 约束
- 北极星面板只能有一个，不允许治理和主权分开成两颗星
- 未接真实状态前禁止高亮为「正常」
- 参考 SSOT：`docs/platform/SIQQIS_711_SELF_EVOLUTION_MASTER_PLAN.md`
