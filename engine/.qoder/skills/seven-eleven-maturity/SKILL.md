---
name: seven-eleven-maturity
description: "711 成熟度评估 — 七维十一层工程成熟度量化"
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->

# 711 成熟度评估技能

## 定位
7 自 + 1 人 + 1 党行为准则与成熟度评分。工程建设顺序遵循三层结构。

## 触发条件
- 用户说「711」「成熟度」「七自」「自描述」「自验证」「自诊断」
- 治理巡检/复盘时自动参考

## 三层工程建设顺序

| 层级 | 维度 | 含义 |
|------|------|------|
| 基座层 | 自描述 → 自验证 → 自诊断 | 说得清、验得清、看得清 |
| 稳态层 | 自愈 → 自组织 | 单体能稳、多体不乱 |
| 高阶层 | 自进化 → 自编程 | 能学习、能受控改写 |

## 执行步骤

1. **运行成熟度评分**
   ```bash
   python scripts/governance/calc_711_maturity.py --json
   ```

2. **解读评分（v2 升级后）**
   - 5 分：声明 True + 真相源可验证
   - 4 分：声明 True + 部分真相源
   - 3 分：声明 True 但缺少真相源绑定
   - 0 分：未声明

3. **自描述覆盖率**
   ```bash
   python scripts/governance/check_self_description_coverage.py --json
   ```

4. **北斗七星映射**
   | 星位 | 711 维度 | 角色 |
   |------|---------|------|
   | 天枢 | 自描述 | 身份锚点 |
   | 天璇 | 自验证 | 边界守门 |
   | 天玑 | 自诊断 | 健康体检 |
   | 天权 | 自愈 | 恢复能力 |
   | 玉衡 | 自进化 | 学习增益 |
   | 开阳 | 自组织 | 协作秩序 |
   | 摇光 | 自编程 | 受控优化 |

## 真相源
- 评分脚本：`scripts/governance/calc_711_maturity.py`
- 母本规范：`docs/platform/PARTY_BUILDING_711_SPEC.md`
- 升级排序：`docs/platform/SIQQIS_711_DIMENSIONS_UPGRADE_AND_ORDERING_SPEC.md`
- 自进化总规划：`docs/platform/SIQQIS_711_SELF_EVOLUTION_MASTER_PLAN.md`
- 数据：`data/governance/711_maturity_scores.json`

## 约束
- 711 的「7」保留，不扩容不缩减
- 规范顺序与工程建设顺序分开
- rubric v2 要求真相源绑定，不再「声明即满分」
