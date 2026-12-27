# 知识图谱契约（EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT）

> 状态：0.5.0 下一波 W3-c 实施基线 · 2026-12-26
> 适用：单发行包（桌宠壳 + 内嵌硅炁核心）
> 关联：[CORE_RUNTIME.md](../design/CORE_RUNTIME.md) §2.4 · [SINGLE_RELEASE_PACKAGE.md](../design/SINGLE_RELEASE_PACKAGE.md) §7 · [install.md](../../install.md)

## 1. 目标与边界

- 产品自包含的本地知识图谱：把**仓（母仓/连仓肢体）· 模块 · 文档 · 代码单元 · 本地记忆**连成图，支持检索/邻域查看/重建，并保持与既有 Wenpu 查询层（`engine/kg_wenpu.py`、`kg_query.py`、`knowledge_graph_query.py`）兼容。
- 自包含：构建脚本 `engine/scripts/search/build_product_kg.py` 只用标准库，只读本机文件与本地记忆库 `engine/data/agent_memory/memories.db`（存在才纳入）；不访问网络、不读写业务数据。
- 诚实缺省：无图/坏图 → `available=false` + `reason`（不造零）；`rebuild` 失败 502 + `error`（不补绿）；`find/热点` 等 miss 不冒充命中。

## 2. 产物布局（`engine/data/`，运行期产物，不进 git / 不进包）

| 文件 | schema | 说明 |
|---|---|---|
| `knowledge_graph.json` | `siqqis.knowledge_graph.v1` | 全量图：`nodes[]`（`id,type,label,module,path,meta`）+ `edges[]`（`source,target,relation,confidence_level,weight`）+ `stats` |
| `kg_lite.json` | `kg_lite.v1` | lite 查询层（产品规模全量节点/边；`module_index` + `governance_coverage`） |
| `kg_skeleton.json` | `kg_skeleton.v1` | 骨架层：≤72 节点（仓 + 模块 + 关键文档 + 入口代码），节点含顶层 `path` 供 `nav_find` |
| `doc_index.json` | — | 文档标题索引：`[{doc_id,title,path,module,type,status}]` |
| `kg_slices/_index.json` + `{module}.json` | `siqqis.kg_slice.v1` | 模块分片：`{nodes,edges,symbol_nodes,symbol_edges}`；索引含 `file/node_count/edge_count/doc_count/symbol_count` |
| `knowledge_graph/manifest.json` | `siqqis.product_kg.manifest.v1` | 构建清单：`built_at`、计数、文件 sha256、来源 |

节点类型：`repo`（母仓 + 连仓肢体）· `module`（core / core-database / core-scripts / pet / tests / ops-scripts / docs-design / docs-ui / docs-ai / docs-other / repos / memory）· `doc` · `code_unit` · `memory`（来自 memories.db 未删除条目，≤300）。
关系（均带 `confidence_level`）：`belongs_to`(extracted，节点→模块/模块→母仓) · `imports`(extracted，Python/JS 相对导入解析) · `references_doc`(extracted，markdown 相对链接) · `documents`(inferred，文档提及代码文件名，≤400 边) · `relates`(inferred，项目记忆→对应肢体仓)。

## 3. 构建与检查

```bash
python engine/scripts/search/build_product_kg.py --json     # 构建（~0.3s）
python engine/scripts/search/build_product_kg.py --check    # 校验产物与 manifest sha256
python engine/kg_wenpu.py find memory                       # Wenpu 查询层
python engine/scripts/search/kg_query.py --node core_scheduler --json
python engine/scripts/search/kg_preflight.py "连仓脉动" --json   # 预检/策略（kg_sufficient | fallback_grep）
```

- `core_scheduler` 每周期追加 `build_product_kg.py --json`（`entry.knowledge_graph` 记 `rc/built_at/counts`；`executed` 含 `PATROL:build_product_kg (知识图谱刷新)`）。
- 置信画像：`engine/scripts/search/kg_confidence.py`（`confidence_profile`，coverage<0.80 或 ambiguous_ratio≥0.25 → candidate_only；无边 → unknown）；Wenpu `hotspots/coupling` 直接消费。
- `kg_preflight.py` 已重写为产品自包含实现（读产品 KG 产物，不再依赖缺失的母仓构建链）。

## 4. 核心路由（siqqis-core 剖面，38 条）

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/siqqis/kg/summary` | 图谱概览 `siqqis.kg_summary.v1`：`available/built_at/node_count/edge_count/by_type/by_relation/top_modules/doc_index_count/counts`；缺图 `available=false, reason=graph_missing` |
| `GET` | `/api/siqqis/kg/search?q=&type=&limit=` | 检索 `siqqis.kg_search.v1`：按 label/id/path 评分；`type` 过滤（doc/code_unit/module/repo/memory）；空查询返回结构化概览条目；返回 `graph` 概览 + `items[]`（`id,type,label,module,path,score`）+ `count/total_matched` |
| `GET` | `/api/siqqis/kg/node?id=<node_id>` | 节点详情 `siqqis.kg_node.v1`：`node + out_edges + in_edges + counts`；未知节点 404 `node_not_found` |
| `POST` | `/api/siqqis/kg/rebuild` | 子进程运行 `build_product_kg.py --json`（≤120s）→ `siqqis.kg_rebuild.v1`：`rebuilt/rc/error/build/graph`；失败 502 |
| `GET` | `/api/siqqis/knowledge/overview` | 只读生命周期总览（记忆 + 图谱 summary/置信画像 + 调度 + 9D），见 [EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md](EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md) |

## 5. 桌宠本机面

| 路由 | 说明 |
|---|---|
| `GET /api/pet/kg?q=&type=&limit=` | 经 `embodiment_bridge.getKnowledge()` 读 core `/api/siqqis/kg/search`，归一为 `siqqis.pet.knowledge.v1`；失败/关闭态诚实 `unavailable/disabled`；缺图时 `graph.available=false` + `reason=graph_missing` |
| `POST /api/pet/kg/rebuild` | 写闸门（同源 + JSON + `x-pet-token`）→ `rebuildKnowledge()` → core `POST /api/siqqis/kg/rebuild`（前端等待上限 ≥130s） |
| `GET /api/pet/kg/node?id=` | 经 `embodiment_bridge.getKgNode()` 读 core `/api/siqqis/kg/node`，归一为 `siqqis.pet.kg_node.v1`（`{ok, schema, state, reason, node, out_edges, in_edges, counts}`）；缺 id 直接失败 `id_required`；404 → `node_not_found` |

UI：左栏「知识」→ `#knowledge-panel` →「知识图谱」tab（`#kg-pane`；默认总览 tab）：搜索框 + 类型筛选（全部/文档/代码/模块/仓库/记忆）+ 搜索；「重建图谱」按钮（写闸门）；状态行显示图规模/构建时刻/命中数或未构建原因；列表行为可点按钮（类型徽标、标题、模块与路径）；**节点详情**（`#kg-detail`）：
- 点击任意结果行 → `GET /api/pet/kg/node?id=` → 展示节点类型/标题/id、模块/路径/置信度/说明（有则显示）、出边与入边关系（最多 20 条，含关系名 + 邻居类型徽标 + 标签 + 总数）；
- 点击出/入边邻居 → 直接加载该邻居节点详情（图谱内连续跳转）；「关闭详情」/Esc 收起详情并保留列表；重建图谱成功自动收起旧详情（节点 id 可能变化）；
- 节点不存在/失败显示中文原因（如「节点不存在或图谱已变化」），不显示空壳假详情；空列表给出重建或 CLI 指引。打开期间随具身轮询自动刷新（`!kgBusy` 防重入）。

## 6. 验收门

- `tests/test_product_kg.py`：fixture 构建断言（节点/边/关系/manifest/check）、GraphEngine + `kg_confidence`、KG 视图/preflight、38 路由 API、调度接线。
- `tests/test_core_profile.py`（38 路由精确集合）、`product_invariants_probe.routes_subset`、`siqqis_release_preflight.route_surface`。
- `test/embodiment_bridge.test.js`（getKnowledge/rebuildKnowledge/getKgNode 成功·404·缺 id·关闭态）、`npm run test:panels`（Electron：点击节点→详情→出边邻居跳转→关闭）、`scripts/verify.mjs`、`lint_frontend.mjs`、`test/ui_layout.check.mjs`（B5c 面板开合）。

## 7. 不做

- 不做 AST 级函数/类符号节点与调用图（当前为文件级 code_unit + imports 边；`symbol_nodes/symbol_edges` 保留空数组以兼容布局）。
- 不做向量嵌入/语义检索（关键词 + 路径/标签评分）。
- 不引入 PostgreSQL/外部服务；不跨机同步；不改项目仓文件。
