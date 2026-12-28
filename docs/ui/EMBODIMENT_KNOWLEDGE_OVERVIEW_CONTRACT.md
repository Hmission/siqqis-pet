# 知识与记忆生命周期总览契约（EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT）

> 状态：0.6.1 实施基线 · 2026-12-27（侧边栏治理：知识合并面板 + 生命周期总览）
> 关联：[EMBODIMENT_MEMORY_CONTRACT.md](EMBODIMENT_MEMORY_CONTRACT.md) · [EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md](EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md) · [PET_INTERACTION_AUDIT.md](PET_INTERACTION_AUDIT.md) · [CORE_RUNTIME.md](../design/CORE_RUNTIME.md) §2.4

## 1. 定位与边界

- **导航合并**：左栏原「记忆」「知识」合并为单一「知识」入口（`#rail-knowledge` → `#knowledge-panel`），面板顶部三 tab：总览（默认）/ 记忆 / 知识图谱。
- **只合并导航与展示，不合并数据层**：记忆仍写 `engine/data/agent_memory/memories.db`（`memory_bridge`）；知识图谱仍是 `build_product_kg.py` 的派生索引（`knowledge_graph*.json`）；两库不混写、不做双向同步。
- **总览只读**：不写任何记忆/图谱/9D 数据；不自动删除、不自动归档；当前 `rotation.mode = "soft_delete_only"`、`auto_archive = false` 如实上报。
- **诚实缺源**：缺库/缺图/缺 9D 数据 → `available=false` + `reason`；不补 0、不造假。9D 总线当前未随单包接入（无 `engine/data/agent_memory/nine_d_memories.json`）→ `reason:"not_integrated"`；若本机存在合法 JSON（`memories` 列表或列表），只读统计 `total/deleted/by_dimension/by_category/pending_sync`。

## 2. 核心路由

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/siqqis/knowledge/overview` | 只读聚合 `schema=siqqis.knowledge_overview.v1`；当前 core 契约 47 条（`tests/test_core_profile.py` + `organ_manifest.core_routes`） |

响应字段（whitelist）：

- `memory`: `{available, reason, stats:{total, deleted, by_scope, by_kind, by_project}, deleted_ratio, last_ingest:{at, freshness:{state, age_sec, max_age_sec}, run}, rotation:{mode, auto_archive, note, active, soft_deleted}}`
  - `last_ingest.at` 来自 `core_scheduler` 状态 `last_memory_mirror_at`；`run` 为最近一次 `last_run.memory_mirror`；新鲜度阈值 `MEMORY_INGEST_MAX_AGE_S=43200`。
- `knowledge_graph`: `{available, reason, summary:{counts, by_type, by_relation, top_modules, built_at, manifest_built_at, ...}, confidence:{usage_policy, reason, coverage, ambiguous_ratio, total_edges, distribution}, last_build:{at, freshness, run}}`
  - `confidence` 复用 `kg_confidence.confidence_profile` 口径（`citable` / `candidate_only` / `unknown`）；`last_build` 来自调度 `last_run.knowledge_graph`；阈值 `KG_MAX_AGE_S=86400`。
- `nine_d`: `{available, reason, source, total, deleted, by_dimension, by_category, pending_sync, last_updated_at, note}`
- `governance`: `{warnings:[string], kg_policy, kg_coverage, memory_deleted_ratio}`；warnings 可能值：`memory_unavailable` / `memory_ingest_stale` / `graph_missing` / `kg_confidence_candidate_only` / `not_integrated`。

## 3. 桌宠本机面

| 路由 | 说明 |
|---|---|
| `GET /api/pet/knowledge/overview` | main.js 代理 → `embodiment_bridge.getKnowledgeOverview()` → core `/api/siqqis/knowledge/overview`；schema `siqqis.pet.knowledge_overview.v1`；失败/关闭态诚实 `unavailable/disabled`，四块数据为 `null` |
| 桥 | `getKnowledgeOverview({env,timeoutMs})` 导出；`KNOWLEDGE_OVERVIEW_SCHEMA` 导出 |

## 4. 面板与图形化（`#knowledge-panel`）

- 结构：头部「知识 · 记忆 · 图谱 · 生命周期」+ 状态芯片 `#knowledge-state-chip` + 关闭；tab 按钮 `#knowledge-tab-overview` / `#knowledge-tab-memory` / `#knowledge-tab-kg`；三 pane `#knowledge-overview-pane` / `#memory-pane` / `#kg-pane`。
- **总览 tab**（`#knowledge-overview`）：
  - 记忆池卡：活跃条数大数字、软删/用户/项目芯片、scope 环图（`conic-gradient`）、类型分布条、宿主导入时间/新鲜度/结果、轮转模式（仅软删除）。
  - 知识图谱卡：节点/边数、节点类型与关系类型条形图、置信口径/覆盖/候选边芯片、构建时间/新鲜度/最近 rc。
  - 生命周期流：宿主记忆导入 → 记忆库（memories.db）→ 知识图谱（派生索引）→ 9D 记忆总线（未接入/只读统计）四步状态点与说明。
  - 治理健康卡：warnings 芯片中文化 + 图谱口径/覆盖/软删占比/自动轮转状态。
  - 「刷新总览」按钮 `#knowledge-refresh`；状态行 `#knowledge-overview-status`；未连上时显示中文原因。
- **记忆 tab**：沿用原记忆面板全部能力（搜索/范围/导入宿主记忆/新增/编辑/两次确认软删）；DOM/路由/写闸门不变。
- **知识图谱 tab**：沿用原知识图谱面板全部能力（搜索/类型筛选/重建/节点详情/入出边/邻居跳转）；DOM/路由/写闸门不变。
- 打开记忆/图谱 tab 时才触发对应数据读取；总览打开/轮询时只在 overview tab 刷新总览。
- 面板互斥、Esc（先收节点详情再关面板）、点击穿透与 `closeOtherPanels("knowledge")` 与旧面板一致。

## 5. 验收门

- `tests/test_knowledge_overview.py`（3 项）：真实数据聚合（记忆 stats/软删比/宿主导入/图谱计数+置信/9D 只读/治理）、缺源诚实（不补 0）、`candidate_only` 告警。
- `tests/test_core_profile.py` / `test_llm_router.py` / `test_core_memory.py` / `test_product_kg.py` / `product_invariants_probe` / `siqqis_release_preflight`：路由契约 47 条（`tests/test_core_profile.py` + `organ_manifest.core_routes` 双向校验）。
- `test/embodiment_bridge.test.js`：`getKnowledgeOverview` 连通/关闭态诚实。
- `npm run test:panels`（16 PASS）：知识面板默认总览渲染 + 切记忆 tab 完成编辑/更新/删除 + 切图谱 tab 完成节点详情/邻居/关闭 + 合并面板关闭。
- `npm run test:ui`：左栏顺序/分组/「工坊」命名/知识三 tab 就位。
- `scripts/verify.mjs`、`lint_frontend.mjs`、`npm run verify` / `verify:core` 全绿。

## 6. 不做（本波）

- 不做自动记忆轮转/归档/物理清理（需单独定义保留期、预览、确认、审计；当前仅软删）。
- 不将 9D 记忆总线写路径并入单包（当前只做缺源诚实与可选只读统计）。
- 不做双向记忆↔图谱同步；图谱重建仍由 `build_product_kg.py` 显式触发/调度刷新。
