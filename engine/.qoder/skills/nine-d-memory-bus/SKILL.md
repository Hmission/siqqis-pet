---
name: nine-d-memory-bus
description: "9D 记忆总线 — 九维数据源装填与保鲜"
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->

# 9D 记忆总线技能

## 定位
九维上下文程序化装填，零 LLM 成本。D1-D9 + D_CONT + D_GOV。

## 触发条件
- 用户说「9D」「记忆总线」「memory bus」「上下文装填」
- route 后自动装填
- 需要诊断记忆维度健康时

## 九维定义

| 维度 | 名称 | 数据源 | 当前状态 |
|------|------|--------|----------|
| D1 | 身份 | manifest + persona | 弱 |
| D2 | cognitive_brief | 认知简报 | 活 |
| D3 | 领域简报 | cognitive_map / 诊断信号 | 弱 |
| D4 | pitfalls | 已知坑洞 | 活 |
| D5 | chain | 执行链 + 协作 | 有 |
| D6 | 语义检索 | **`$SIQQIS_STORAGE_ROOT/data/memory_graph/index/by-file` + `by-module`**（+ `by-concept` LLM 层待填） → fallback `project_search.search_semantic` | **活（需 `task_hint`）** · 走 NAS · 单 query ~17s（iter-006 实测：7/7 query loaded · hits=3 · tokens≈150） |
| D7 | king_anchors | `$SIQQIS_STORAGE_ROOT/data/king_anchors.jsonl`（last 5 entries） | **活**（iter-006 实测：loaded · tokens=132） |
| D8 | lineage | `$SIQQIS_STORAGE_ROOT/data/rl/lineage.jsonl` last 3 + `memory_graph/nodes.jsonl` 投影 Decision/Fix | **活**（iter-006 实测：loaded · tokens=171 · source=`lineage.jsonl+memory_graph`） |
| D9 | 任务图 | 任务依赖图 + `memory_graph` by-date 会话计数投影 | 弱（增强） |
| D_CONT | continuity | 连续性契约 | 有 |
| D_GOV | governance | 治理包（Console） | 有 |

## 执行步骤

1. **检查维度健康**
   ```bash
   python -c "
   from scripts.agent.memory_bus import assemble_memory_package
   pkg = assemble_memory_package('zhuo-mu-niao', 'check', stats_only=True)
   import json; print(json.dumps(pkg, indent=2, ensure_ascii=False))
   "
   ```

2. **诊断空维度**
   - 空维度超过 3 个：触发 agent_inbox 告警
   - D7：会话闭环可写 `data/king_anchors.jsonl`（与 `king_evolution/anchors.jsonl` 合并装填）
   - D8：运行 `python scripts/agent/evolution_lineage.py --ingest-spot-check` 或依赖 `session_closure` 内 `session_evolve_step`

3. **装填环境差异**
   - Cursor：≤1500 tok（精简模式）
   - Console：≤2800 tok（完整模式，含 D_GOV）

## 真相源
- 代码：`scripts/agent/memory_bus.py` → `assemble_memory_package`
- 规划：`docs/platform/SIQQIS_9D_MEMORY_BUS_PLANNING.md`
- 仲裁：`docs/platform/waves/WAVE_69_9D_MEMORY_ARBITRATION.md`

## 约束
- 装填零 LLM 成本（D6 语义检索若走模型需标注）
- 禁止第二事实宇宙（Wave 69 红线）

## transcripts 知识图谱接入
- 真相源（**NAS**）：`$SIQQIS_STORAGE_ROOT/data/memory_graph/nodes.jsonl` + `edges.jsonl`（由 `scripts/agent/transcript_distiller.py` 从 `agent-transcripts/*.jsonl` 蒸馏）
- 落盘路径：`.env.development#SIQQIS_STORAGE_ROOT=<数据盘>`（NAS UNC：`<NAS数据根>`）
- memory_graph **不入 git**（按 `SIQQIS_KEEP_WAKING_SSOT §3` P1 层 · NAS 自带冗余）
- 首跑产物（2026-04-18 夜 · `--rules-only`）：nodes.jsonl 5.4MB · edges.jsonl 14MB · 11243 节点 · 35640 边 · 3882 Session / 6695 File / 335 Commit / 92 Module · 截至 2026-04-19 00:10 增量
- D6 命中路径：`_load_knowledge(task_hint)` 先查 `index/by-concept` + `by-file` + `by-module`（lowercase substring match），命中取 sessions → 扫 `nodes.jsonl` 取 Session 节点 → 按 `mtime` 倒排 top 3；全空 → fallback `search_semantic`
- D8 叠加路径：`_load_evolution_lineage` 读 `lineage.jsonl` 的 last 3 + `_load_memory_graph_decisions` 从 `nodes.jsonl` 投影 Decision/Fix 节点（规则层不生成 · 需 LLM 层）
- D9 叠加路径：`_load_dag_status` 在无活跃图时附带 `index/by-date/*.json` 汇总（`total_sessions` + 近 3 月计数）
- 查询接口：`python scripts/agent/memory_graph_query.py --what {similar_sessions,concept_timeline,bug_history,carry_forward,summary}`（含 `--file` / `--concept` / `--since`）

## 调用契约 · 2026-04-19 iter-006 验证

### D6 激活条件
- **必须传 `task_hint`**：`assemble_memory_package(agent_id, trace_id, task_hint="关键词")`
- 无 `task_hint` → D6 `status=skipped`（`_load_knowledge("")` 分支 · 属设计行为非 bug）
- 有 `task_hint` → 遍历 `by-concept/by-file/by-module` 索引 lowercase substring 匹配 → 命中取 top-3 最新 session brief

### 路径 resolution 依赖
- `memory_graph_paths.py` → `utils.storage_roots.get_data_root()` → `os.getenv("SIQQIS_STORAGE_ROOT")`
- `get_data_root()` 正确解析依赖 `utils.env_bootstrap.bootstrap()` 加载 `.env.development`
- `memory_bus.py`（L49-58）初始化时**已自调 bootstrap**
- **任何直接使用 `memory_graph_paths` 常量的脚本都必须先调 `bootstrap()`**，否则 fallback 到 `<旧项目数据根>/`（无数据 · 易误判"未产出"）

### 性能观察
- 单 query 约 **17s**：NAS UNC IO + `nodes.jsonl` O(n) 全表扫 + 6712 个 `by-file/*.json` 小文件遍历
- 人工触发可接受；heartbeat/autopilot 场景建议设置超时或加本地缓存

### 数据分层
- **规则层**（`--rules-only` · 已跑）：Session / File / Module / Date 索引齐
- **LLM 层**（`--llm` · **未跑**）：Concept / Bug 索引空
- 目录 `index/by-concept` / `index/by-bug` 存在但 0 文件

## 已知待办 · 候选（iter-006/007 记录）

| # | 内容 | 影响 | 优先级 |
|---|------|------|--------|
| GAP-B | NAS + O(n) 扫描 · 单 query 17s | heartbeat 放大 | 中（可选方案：本地镜像 / nodes.jsonl 加 id→offset 索引 / by-file 改 sqlite） |
| GAP-C | LLM 层未跑 · `by-concept/by-bug` 空 | 概念级 D6 / Decision 级 D8 缺席 | 低（规则层已够多数场景） |
| GAP-D | `assemble_memory_package` 无 hint 默认 skip D6 | 需调用方显式传 hint | 已在"调用契约"显式记录 |
| GAP-E | 增量蒸馏未守护化 | 新 session 须手动触发 `--rules-only` 才入图 | 中（`SIQQIS_KEEP_WAKING_SSOT §2.3 M4` 候选） |

## Qoder 记忆桥接 (ADR-0227)

9D 记忆总线通过桥接层同步到 Qoder IDE 记忆存储。

### 架构
```
9D Memory Bus (治理) → qoder_memory_bridge.py (桥接) → Qoder UpdateMemory (存储)
```

### 触发
- gate/route/return/handoff 时自动执行（`sync_to_qoder=True`）
- startup_memory_fetch 调用时自动执行
- 手动触发：`python -c "from scripts.agent.qoder_memory_bridge import *; ..."`

### 映射
| 9D 维度 | Qoder Category |
|---|---|
| D4 (伤疤) | common_pitfalls_experience |
| D5 (链路上文) | expert_experience |
| D7 (用户锚定) | project_introduction |
| D8 (演化) | important_decision_experience |

### 消费待同步清单（Qoder 侧）
```python
from scripts.agent.qoder_memory_bridge import read_sync_manifest, mark_synced
m = read_sync_manifest()
if m and not m.get('synced'):
    for item in m['pending']:
        UpdateMemory(action='create', title=item['title'], ...)
    for mid in m.get('deletion_candidates', []):
        UpdateMemory(action='delete', id=mid)
    mark_synced(m['manifest_id'])
```

### 代码
- 桥接：`scripts/agent/qoder_memory_bridge.py`
- 集成点：`memory_bus.py` (sync_to_qoder 参数)
- 调用点：`agent_router_*_support.py` + `startup_memory_fetch.py`
- SSOT：`docs/platform/MEMORY_SYSTEM_ARCHITECTURE_SSOT.md`
- ADR：`docs/adr/ADR-0227_9D_QODER_MEMORY_BRIDGE.md`
