---
name: parallel_slot_optimizer
description: "并行槽位利用优化 — 基于历史数据的agent调度优化"
disable-model-invocation: true
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->
<!-- provenance: 2026-05-12 · 14专工工具链升级 · P2鸿雁 -->
agent: parallel_slot_optimizer|并行槽位优化|雁某→用户|数据驱动的调度优化

# 并行槽位优化 Skill

> 基于agent历史完成时间数据，优化并行槽位分配，提升DAG执行效率。

## 何时触发

- 鸿雁规划多专工并行任务时
- DAG调度执行前
- 用户问"能不能更快？"

## 优化策略

### 数据驱动的槽位分配

```
┌─ 输入: DAG任务图 + agent历史数据 ──────────────┐
│ agent_id | 平均完成时间 | 成功率 | 资源消耗     │
│ zhuo-mu-niao | 120s | 95% | medium           │
│ hei-xiong-jing | 90s | 98% | low             │
│ ...                                           │
├─ 优化计算 ────────────────────────────────────┤
│ 1. 识别关键路径 (longest dependency chain)     │
│ 2. 关键路径上的任务优先分配                    │
│ 3. 非关键路径的任务填充空闲槽位                │
│ 4. 考虑agent并发能力(单agent最多同时3任务)     │
│ 5. 预估总完成时间                             │
├─ 输出: 优化后的调度计划 ───────────────────────┤
│ slot-1: [zhuo-mu-niao(120s)]                  │
│ slot-2: [hei-xiong-jing(90s), hu-mei-ren(80s)]│
│ slot-3: [qing-she-ya-tou(150s)]               │
│ 预估总时间: 240s (vs 序列 440s, 节省45%)       │
└────────────────────────────────────────────────┘
```

## 与鸿雁的协作

- 鸿雁规划DAG → 自动运行parallel_slot_optimizer
- 优化结果 → 鸿雁调整调度计划
- 实际执行数据 → 反馈更新agent历史数据

## 检查清单

- [ ] agent历史数据已加载？
- [ ] 关键路径已识别？
- [ ] 槽位分配无冲突？
- [ ] 预估时间合理？
- [ ] DAG无死锁风险？
