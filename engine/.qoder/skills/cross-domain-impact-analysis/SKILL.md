---
name: cross-domain-impact-analysis
description: "跨域影响分析标准化流程 — KG CLI (Wenpu) 问谱驱动"
disable-model-invocation: true
version: "2.0.0"
---
<!-- D-FORMAT:v3 -->
<!-- provenance: 2026-05-12 · 14专工工具链升级 · P2女妖 · v2.0 迁至KG CLI -->
agent: cross-domain-impact-analysis|跨域影响分析|奴家→用户|KG驱动的跨域诊断

# 跨域影响分析 Skill

> v2.0: 已从 GitNexus + Mimir 迁至 KG CLI (Wenpu)，遵循 AGENTS.md §4.3 问谱优先协议。

## 何时触发

- 架构变更前（改一个模块，想知道影响哪些模块）
- 风险评估时
- 女妖被路由做跨域分析
- 用户问"改这里会影响哪里？"

## 分析维度

| 维度 | 分析内容 | 工具 |
|------|---------|------|
| 调用链 | 谁调用了目标函数/类？目标又调用了谁？ | Wenpu.who_calls |
| 影响半径 | 1-hop, 2-hop, 3-hop 爆炸半径 | Wenpu.impact / Wenpu.blast |
| 语义搜索 | 跨域关联文档、相似模式 | Wenpu.ask / Wenpu.find |
| 配置影响 | 配置变更影响哪些运行时行为？ | Wenpu.find (配置类查询) |

## 工作流

```
┌─ Phase 1: 目标定位 ────────────────────────────┐
│ 确定变更目标(文件/函数/类/配置)                │
│ Wenpu.find → 定位目标节点 + 关联文档            │
├─ Phase 2: 1-hop影响 ───────────────────────────┤
│ 直接调用者/被调用者/配置消费者                  │
│ Wenpu.who_calls + Wenpu.impact(depth=1)        │
│ 列出全部1-hop影响文件+函数                      │
├─ Phase 3: 跨域扩散 ────────────────────────────┤
│ 2-hop+ 扩散 → 跨模块影响                       │
│ Wenpu.blast(depth=3) → 关联文档                │
│ Wenpu.ask → 语义搜索跨域关联                    │
│ 标注: 前端/API/引擎/数据库/配置                 │
├─ Phase 4: 风险评估 ────────────────────────────┤
│ 每个影响节点: 影响类型(read/write/contract)     │
│ 高风险: contract变更 → 必须同步更新             │
│ 中风险: write影响 → 需要验证测试                │
│ 低风险: read影响 → 仅需确认无异常               │
├─ Phase 5: 输出报告 ────────────────────────────┤
│ 爆炸半径图(节点+连线+风险标注)                  │
│ 推荐修复顺序(先高风险→中→低)                   │
│ 回归测试范围建议                                │
└─────────────────────────────────────────────────┘
```

## KG CLI 命令速查

```python
from scripts.search.kg_wenpu import Wenpu

# 定位目标
Wenpu.find("function_name or file_path")

# 调用链分析
Wenpu.who_calls("function_name")

# 影响分析 (1-hop / 2-hop / 3-hop)
Wenpu.impact("target", depth=2)

# 爆炸半径
Wenpu.blast("target", depth=3)

# 语义搜索
Wenpu.ask("跨域关联描述")
```

降级链: Wenpu → Grep → Glob → Read (AGENTS.md §4.3)

## 输出模板

```markdown
# 跨域影响分析 - {变更描述}

## 变更目标
- 文件: `path/to/file.py`
- 函数/类: `function_name`
- 变更类型: {contract/write/read}

## 爆炸半径
### 1-hop (直接影响)
- `a.py::func_a` [HIGH] - 调用目标，需同步更新
- `b.py::func_b` [MED] - 消费目标输出

### 2-hop (间接影响)
- `c.tsx` [MED] - 前端展示受影响字段

## 回归测试范围
- 测试 a.py::func_a
- 测试 b.py::func_b
- E2E: 用户旅程 X

## 风险总评: HIGH / MED / LOW
```

## 与女妖的协作

- 女妖被路由做跨域分析 → 自动触发本Skill
- 分析结果 → 女妖向用户汇报
- 高风险 → 建议路由对应专工执行
