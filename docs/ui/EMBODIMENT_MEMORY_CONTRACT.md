# 跨项目记忆契约（EMBODIMENT_MEMORY_CONTRACT）

> 状态：0.5.0 下一波 W3-b 实施基线 · 2026-12-26
> 适用：单发行包（桌宠壳 + 内嵌硅炁核心）
> 关联：[CORE_RUNTIME.md](../design/CORE_RUNTIME.md) §2.3 · [SINGLE_RELEASE_PACKAGE.md](../design/SINGLE_RELEASE_PACKAGE.md) §7 · [install.md](../../install.md)

## 1. 目标与边界

- 产品核心管理**用户记忆**（长期偏好/经验）与**项目记忆**（按项目 id 归属，如连仓登记的肢体仓 id），支持检索、新增、从宿主/项目 markdown 只读导入，并在对话时按关键词自动参考。
- **自包含**：独立 SQLite 库 `engine/data/agent_memory/memories.db`（WAL）；不依赖 PostgreSQL、不写 `siqqis_core.db`（哨兵镜像库不受影响）、不访问网络、不写宿主 `MEMORY.md`（只读导入主题文件，跳过 `MEMORY.md` 索引与备份文件）。
- **诚实失败**：非法 scope / 缺 content / project 缺 project_id / 缺目录 → 4xx + 明确 `error`；无命中即空，不造记录；注入失败绝不打断对话（空上下文继续）。

## 2. 存储（`engine/database/bridges/memory_bridge.py`）

`core_memories` 表：`id`(PK) / `stable_id`(UNIQUE) / `scope`(user|project) / `project_id` / `kind`(preference|decision|pattern|fact|note 或宿主原类型) / `title` / `description` / `content` / `tags`(逗号串) / `source`(manual|host_memory|project_file|api) / `source_file` / `content_hash` / `created_at` / `updated_at` / `deleted_at` / `metadata`(JSON)。

- 路径覆盖：`SIQQIS_MEMORY_DB`；宿主记忆候选目录覆盖：`SIQQIS_HOST_MEMORY_DIRS`（os.pathsep 分隔）。
- `upsert_memory(stable_id)`：同 stable_id 同内容 → `unchanged`；内容/标题/标签等变化 → `updated`；新 → `inserted`。
- 检索：`search_memories(q, scope, project_id, kind, limit)`；关键词切分 = ASCII 词 + 中文整词（≤4 字）或二元组（>4 字），大小写不敏感 LIKE；按 `updated_at` 倒序；`limit` 1..200。
- 更新：`update_memory(memory_id, ...)` 合并字段后走 `upsert_memory(stable_id=...)`；不存在/已软删返回 None；project 缺 id 抛 `ValueError`；`delete_memory` 对已软删条目返回 False（404），`hard=True` 物理删。
- 统计：`stats()` → `{total, deleted, by_scope, by_kind, by_project, db}`。

## 3. 导入（`ingest_markdown`）

- `scope=user` 且未给 `root`：按顺序尝试 `SIQQIS_HOST_MEMORY_DIRS` 或 `~/.qoder-cn/memory`、`~/.cursor/memory`、`~/.dsh/memory` 中存在的目录；一个都没有 → `ok=true, files_scanned=0, note="no_host_memory_dirs"`（诚实空态，不算故障）。
- 给定 `root`：递归扫描该目录 `*.md`（跳过隐藏目录/node_modules/`MEMORY.md`/`*.bak*`；单文件 ≤512KB、单次 ≤800 文件）。
- frontmatter 解析：`name`/`title` → 标题；`description` → 描述；`metadata.type` 或 `type` → kind（无则按文件名 `feedback-` 前缀给 `preference`，否则 `note`）；正文为 content。
- stable_id：显式 root → `file:<scope>:<project_id>:<relpath>`；宿主默认目录 → `host_memory:<root名>:<stem>`；重复导入幂等。
- 返回：`{ok, scope, project_id, roots, files_scanned, inserted, updated, unchanged, skipped, errors, note?}`。

## 4. 核心路由（siqqis-core 剖面，46 条）

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/siqqis/memory?scope=&project_id=&q=&kind=&limit=` | 检索/列表 → `siqqis.memory.v1`：`{ok, schema, generated_at, query, items, count, stats}`；非法 scope → 400 |
| `POST` | `/api/siqqis/memory/add` | body `{scope, project_id?, title?, content, kind?, description?, tags?}` → `{ok, schema, entry}`；缺 content / 非法 scope / project 缺 id → 400 |
| `POST` | `/api/siqqis/memory/ingest` | body `{scope, root?, project_id?}` → 导入摘要（同 §3）；`ok=false` → 400 |
| `POST` | `/api/siqqis/memory/update` | body `{id, ...fields}`（title/content/kind/description/tags/project_id/scope 任意组合）→ `{ok, schema, entry}`；缺 id 400 `id_required`；非法 scope/缺内容 400；不存在/已删 404 `memory_not_found` |
| `POST` | `/api/siqqis/memory/delete` | body `{id, hard?}` → `{ok, id, hard, stats}`（默认软删）；缺 id 400；不存在/已删 404 `memory_not_found` |
| `GET` | `/api/siqqis/knowledge/overview` | 只读生命周期总览（记忆 stats/软删/宿主导入/轮转 + 图谱 + 9D + 治理告警），见 [EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md](EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md) |

## 5. 对话注入（`api/llm_router.py`）

- `build_messages(question, history, memory_context="")`：非空记忆上下文作为第二条 system 消息注入（≤4000 字）。
- `POST /api/llm/ask`：响应增 `memory_used`（命中记忆条数）；`POST /api/llm/think-stream`：`meta` 事件增 `memory_used`。
- 上下文由 `memory_bridge.build_context(question, limit=3, max_chars=1200)` 生成：按问题关键词检索全 scope（用户+项目），无命中返回空（不注入垃圾记忆）；异常静默降级为空（不打断对话）。

## 6. 调度（`core_scheduler` PATROL-33，due 6h）

- 跑 `python engine/scripts/agent/memory_cli.py ingest --scope user --json`（宿主记忆目录只读导入）；`entry.memory_mirror` 记 `{ran, ingest_rc, files_scanned, inserted, updated, unchanged, skipped, note}`；`executed` 含 `PATROL-33:memory_cli ingest --scope user (跨项目记忆导入)`。

## 7. CLI（`engine/scripts/agent/memory_cli.py`）

```bash
python engine/scripts/agent/memory_cli.py list [--scope user|project] [--project ID] [--limit N] [--json]
python engine/scripts/agent/memory_cli.py search <关键词> [--scope ...] [--project ID] [--json]
python engine/scripts/agent/memory_cli.py add --scope user|project [--project ID] --title T --content C [--kind K] [--tags a,b] [--json]
python engine/scripts/agent/memory_cli.py ingest --scope user|project [--root DIR] [--project ID] [--json]
python engine/scripts/agent/memory_cli.py delete --id ID [--hard] [--json]
python engine/scripts/agent/memory_cli.py stats [--json]
```

项目记忆导入示例：`memory_cli.py ingest --scope project --project my-project --root D:\work\my-project\docs`。

## 8. 桌宠本机面

| 路由 | 说明 |
|---|---|
| `GET /api/pet/memory?scope=&q=&project_id=&limit=` | 经 `embodiment_bridge.getMemory()` 读 core；失败/关闭态诚实 `unavailable/disabled` + `reason`，`items:[]`、`stats:null` |
| `POST /api/pet/memory/add` | 写闸门（同源 + JSON + `x-pet-token`）→ `addMemory()` → core `/api/siqqis/memory/add` |
| `POST /api/pet/memory/ingest` | 写闸门 → `ingestMemory()` → core `/api/siqqis/memory/ingest`（前端等待上限 ≥60s） |
| `POST /api/pet/memory/update` | 写闸门 → `memoryUpdate()` → core `/api/siqqis/memory/update`；缺 id 直接失败 `id_required` |
| `POST /api/pet/memory/delete` | 写闸门 → `memoryDelete(id)` → core `/api/siqqis/memory/delete` |

UI：左栏「知识」→ `#knowledge-panel` →「记忆」tab（`#memory-pane`；默认总览 tab）：搜索框 + 范围（全部/用户/项目）+ 搜索；「导入宿主记忆」；记忆表单（标题 / 范围 / 项目 id / 内容 / 类型 / 标签）；列表显示条目标题、scope/项目徽标、kind、内容预览、标签/更新时间/来源，并为每条提供「编辑」「删除」：
- **编辑**：点击后预填表单（标题/内容/类型/标签/范围/项目 id），按钮切「更新记忆」+ 编辑提示 +「取消编辑」；保存 → `POST /api/pet/memory/update`（`id` + 字段，tags 以数组回写）；成功后清空编辑态并刷新；
- **删除**：两次点击确认（首次→「再点确认删除」，5 秒未确认复位且不发请求；再次点击 → `POST /api/pet/memory/delete`，默认软删）；删掉正在编辑的条目会同步清空编辑态；
- 状态行显示命中数/库统计或中文失败原因；空态给出导入与新增指引。

## 9. 验收门

- `tests/test_core_memory.py`：往返 CRUD/scope 隔离/检索/软硬删除/stable_id 幂等/导入幂等/宿主目录缺省/注入/46 路由/API（含 update 改标题与重复 delete 404）。
- `tests/test_core_profile.py`（46 路由精确集合）、`product_invariants_probe.routes_subset`、`siqqis_release_preflight.route_surface`。
- `test/embodiment_bridge.test.js`（getMemory/addMemory/ingestMemory/memoryUpdate/memoryDelete）、`npm run test:panels`（Electron：编辑预填→更新→两次点击删除→空态）、`scripts/verify.mjs` 静态门、`lint_frontend.mjs`。

## 10. 不做

- 不把记忆写回宿主 `MEMORY.md` / 宿主索引（宿主文件只读）。
- 不做向量嵌入/语义检索（当前为关键词 LIKE；避免引入模型/服务依赖）。
- 不做跨机器同步；不做项目权限分级（本机单用户产品模型）。
- 桌面删除默认软删（`deleted_at`），不暴露「彻底删除 / 回收站恢复」；需要硬删/恢复走 `memory_cli.py delete --hard` 或数据库运维（避免桌面误删不可逆）。
