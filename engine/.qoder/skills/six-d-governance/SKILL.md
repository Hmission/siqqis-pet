---
name: six-d-governance
description: "6D 治理 — 链·簇·面·锚·态·策系统化诊断"
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->

# 6D 治理技能（链·簇·面·锚·态·策）

## 定位
轻量结构化治理解释层。6D 必须可执行、禁止长文灌入 memory_bus。

## 触发条件
- 用户说「6D」「治理包」「六维」「链簇面锚态策」
- debug-recon 侦查阶段自动产出 6D 包
- return 遥测中附加 `six_d_pack`

## 6D 维度定义

| 维度 | 含义 | 回答什么 |
|------|------|----------|
| 链(chain) | 当前执行链路 | 从哪来、到哪去、经过哪些节点 |
| 簇(cluster) | 相关模块聚类 | 影响范围有多大 |
| 面(surface) | 问题/任务表面特征 | 长任务/短任务/侦查/修复 |
| 锚(anchor) | 决策锚点 | 这次改动基于什么证据 |
| 态(state) | 当前系统状态 | 健康/降级/恢复中 |
| 策(strategy) | 推荐策略 | 下一步该做什么 |

## 执行步骤

1. **侦查阶段产出 6D**
   在 debug-recon 完成后，按六维组装结构化包：
   ```python
   six_d = {
       "chain": "gate → route(zhuo-mu-niao) → recon → fix",
       "cluster": ["agent_router", "governance_packet"],
       "surface": "short_fix",
       "anchor": "governance_health_check 失败项: test_server_health",
       "state": "degraded",
       "strategy": "fix_root_cause_then_verify"
   }
   ```

2. **体积约束**
   - Cursor 环境：≤120 tokens
   - Console 环境：≤180 tokens
   - 超出则只保留 chain + state + strategy

3. **检入路径**
   - return 的 `--trace` JSON 中 `six_d_pack` 字段
   - `governance_packet.build_governance_packet_from_perception` 自动生成

## 真相源
- 协议：`docs/platform/SIQQIS_6D_GOVERNANCE_COST_AND_EXECUTION_PROTOCOL.md`
- 代码：`scripts/agent/governance_packet.py` → `GovernancePacket`
- return 遥测：`docs/platform/GOVERNANCE_RETURN_TELEMETRY_SSOT.md`

## 约束
- 6D 不进长 prompt；须改变下游动作（recon/fix/validation/handoff），否则无效
- 默认仅 debug/recon 专工产出
