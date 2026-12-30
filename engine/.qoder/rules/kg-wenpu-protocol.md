---
description: "问谱优先协议详细执行规范 — Wenpu API 入口、查询决策树、降级链。AGENTS.md §4.3 指向本文件。"
globs:
alwaysApply: false
---

# 问谱优先协议 (AGENTS.md §4.3 详细执行规范)

> SSOT: `docs/platform/793_WENPU_AGENT_NAVIGATION_SSOT.md`
> 触发: 任何代码定位/文档查找/关系查询前

## 问谱统一入口

```python
from scripts.search.kg_wenpu import Wenpu

Wenpu.find("review_endpoints.py")       # 文件定位
Wenpu.who_calls("agent_router.py")      # 调用关系
Wenpu.related_docs("太极引擎")           # 文档导航
Wenpu.where_is("消息幂等性")             # 语义定位
Wenpu.module_of("kg_engine.py")         # 归属模块
Wenpu.impact("agent_router.py")         # 影响分析
Wenpu.blast("kg_engine.py")             # 爆炸半径
Wenpu.ask("自然语言查询")                # 自动路由
```

## 查询决策树

| 任务类型 | 问谱命令 | 说明 |
|---------|---------|------|
| 定位文件/符号 | `Wenpu.find(<kw>)` | L0 骨架优先，0.01s |
| 调用/依赖关系 | `Wenpu.who_calls(<file>)` / `Wenpu.who_depends(<file>)` | 图谱关系导航 |
| 文档查找 | `Wenpu.related_docs(<topic>)` | 文档关系链 |
| 语义定位 | `Wenpu.where_is(<concept>)` | 代码+文档位置 |
| 归属模块 | `Wenpu.module_of(<file>)` | 模块信息 |
| 改前影响分析 | `Wenpu.impact(<file>)` | BFS 2 层关联 |
| 爆炸半径 | `Wenpu.blast(<file>)` | 有向 BFS 3 层 |
| 自然语言查询 | `Wenpu.ask(<query>)` | 自动意图分类 |

## 降级链（问谱查不到时才用）

```
① Wenpu.ask()/find()/...（问谱内置）
② Wenpu.call()（问谱动态工具）
③ Wenpu.generate()（智能体自写查询工具 → 注册 → 立即复用）
④ Grep（仅当前 3 层均无结果时）
⑤ Glob → ⑥ Read
```

- 问谱不可用时 `knowledge_graph_query.py` 返回降级策略
- Grep 前必须有问谱查询结果作为证据
- **宁写工具不写 Grep**：查询工具可沉淀为系统能力，Grep 是一次性的

## 强制机制

- `.qoder/hooks/tool-sequence-guard.py` PreToolUse 硬阻断 Grep/Glob/Read（未走问谱 → exit 2）
- `.qoder/hooks/tool-sequence-tracker.py` PostToolUse 检测 Bash 中的 KG CLI 调用并置标
- 逃生口: `SIQQIS_TOOL_SEQUENCE_DISABLE=1`
