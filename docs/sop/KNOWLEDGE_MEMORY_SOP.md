# 记忆 / 知识图谱 / 思考框架 SOP

## 1. 跨项目记忆

- 存储：独立 SQLite `engine/data/agent_memory/memories.db`（用户/项目记忆，软删，独立于 `engine/data/chat/`）。
- API：`GET /api/siqqis/memory`；`POST /api/siqqis/memory/{add,ingest,update,delete}`；`/api/llm/*` 按关键词自动注入相关记忆（`memory_used`）。
- 宿主记忆只读导入：`core_scheduler` PATROL-33 每 6h `memory_cli.py ingest --scope user --json`（只读 `~/.qoder-cn/memory` 等，跳过索引与备份）。
- 桌宠左栏「记忆」：搜索 / 新增 / 编辑 / 两次确认软删 / 导入。
- CLI：

```powershell
python engine/scripts/agent/memory_cli.py ingest --scope user --json
python engine/scripts/agent/memory_cli.py search "<关键词>" --json
```

## 2. 知识图谱

- 构建：`python engine/scripts/search/build_product_kg.py --json`（docs / repos / code / memory → `engine/data/{knowledge_graph.json,kg_lite.json,kg_skeleton.json,doc_index.json,kg_slices/}`）。
- 调度：`core_scheduler` 每周期自动刷新。
- API：`GET /api/siqqis/kg/{summary,search,node}`、`POST /api/siqqis/kg/rebuild`、`GET /api/siqqis/knowledge/overview`。
- 桌宠左栏「知识」：总览 / 记忆 / 知识图谱三 tab；节点详情 + 入出边 + 邻居跳转。
- 诚实边界：不做向量语义检索与 AST 函数级调用图；缺源返回空态不补造。

## 3. 思考框架

- 种子：`engine/data/thinking_framework/{nodes/*.yaml,edges.yaml,_index_compact.md}`（随包 tracked）。
- 状态接口：`GET /api/siqqis/thinking_framework/status`；文档化见节点 yaml 与 `_index_compact.md`。

## 4. 验收

```powershell
python scripts/siqqis_ops.py verify --json
python -m unittest tests.test_core_memory tests.test_product_kg tests.test_knowledge_overview -q
```
