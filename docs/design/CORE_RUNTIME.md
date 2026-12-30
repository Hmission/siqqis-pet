# 单软件核心运行时设计（siqqis-core）

> 状态：0.6.1 实施基线 · 2026-12-28（轻量 ReAct 工作台）
> 关联：[LIFE_SERVICE_RUNTIME.md](LIFE_SERVICE_RUNTIME.md) · [../BRAND_NEUTRALITY_CONTRACT.md](../BRAND_NEUTRALITY_CONTRACT.md) · [../SYNC_BASELINE_0.4.0.md](../SYNC_BASELINE_0.4.0.md)

## 1. 铁律

- **一个用户 = 一个核心 = 一个数据根**：`siqqis-core` 默认只监听 `127.0.0.1:8899`，数据根默认 `engine/data/`。
- **单一常驻后端**：不再拉起 8099 生命守护进程；后台周期任务由 core 进程内 `core_scheduler` 承担。
- **诚实失败**：缺数据/缺库/缺配置一律 `fail`/`unknown`/`missing`，不补绿、不写 0 冒充。
- **路由白名单**：core 剖面只挂桌宠具身桥与公开投影真实消费的接口；dev 面板/治理路由不进 core。

## 2. 剖面与路由

`engine/siqqis_core/src/siqqis_core/api/serve.py` 提供两个剖面：

| 剖面 | 入口 | 用途 |
|---|---|---|
| `full`（默认） | `python -m siqqis_core.api.serve serve` | 8888 身体窗口后端（全量路由） |
| `siqqis-core` | `python -m siqqis_core.api.serve serve --profile siqqis-core --host 127.0.0.1 --port 8899` | 单软件核心（47 条：`/healthz` + 44 数据路由 + 2 条 core LLM 路由） |

core 路由由 `api/siqqis_core_router.py` **显式**构建（子路由体 + observation/chat 投影，含会话路由），不加载全量 `siqqis_router`，也不加载 8 个 dev body（`mind_body`/`north_star_body`/`blocks_body`/`nodes_body`/`model_health_body`/`organization_health_body`/`life_chain_body`/`dashboard_snapshot`）。契约测试：`tests/test_core_profile.py`。

core 47 路由：`/healthz`；数据 44 条 —— `/api/siqqis/observation`、`/api/siqqis/skyeye`、`/api/siqqis/vitals`、`/api/siqqis/firewall/situation`、`/api/siqqis/firewall/control/{status,confirm,apply}`、`/api/siqqis/evolution/{pending,accept/{id},reject/{id}}`、`/api/siqqis/chat/{stream,history}`、会话工作台 9 条 `/api/siqqis/chat/sessions`、`/sessions/{session_id}`、`/sessions/{session_id}/{messages,runs,todos,compact,close,stop}`、`/api/siqqis/chat/approvals/{approval_id}/decide`、`/api/siqqis/outbox`（含 `/{item_id}/ack`、`ack-all`、`ack-batch`、`restore-batch`、`stream`）、`/api/siqqis/subrepos`、`/api/siqqis/subrepos/{pulse,register,remove}`、`/api/siqqis/memory`、`/api/siqqis/memory/{add,ingest,update,delete}`、`/api/siqqis/kg/{summary,search,node,rebuild}`、`/api/siqqis/knowledge/overview`、`/api/honey/{free-login,admin/probe,bait}`；core LLM 2 条 —— `POST /api/llm/ask`、`POST /api/llm/think-stream`（委托 `chat_react`；模型解析链见 §2.1，未配置返回 503/SSE error `model_not_configured`）。

### 2.1 core 内置 LLM 模型解析链（`siqqis_core.model_config`）

1. **显式覆盖**：`SIQQIS_MODEL_ENDPOINT` + `SIQQIS_MODEL_NAME`（可选 `SIQQIS_MODEL_API_KEY`/`SIQQIS_MODEL_PROVIDER`）。
2. **本机用户配置（发行产品主路径）**：`<data_root>/model_config.json`（默认 `engine/data/model_config.json`，`SIQQIS_MODEL_CONFIG_FILE` 可覆盖）。由桌宠对话面板内「模型设置」写入（`POST /api/pet/model-config`，本机写闸门），schema `siqqis.model_config.v1`：`{provider, endpoint, model, api_key, updated_at}`。**发行包不携带任何 Key**（`data/` 不进 payload、不进 git）；密钥不回显、不打印。每次调用时解析（保存即生效，无需重启 core）。
3. **API 配置中心卡片（母仓/开发态兼容）**：读 `data/gateway/configs.json`（路径可按 §3 覆盖）→ 选卡（`SIQQIS_MODEL_CONFIG_ID` → `config/sub_brain.py::SUB_BRAIN_CONFIG_ID` → 首个可用 chat-completions LLM 卡；跳过停用/非 llm/仅 `/responses` 卡）→ 用加密钥匙解密 `credentials.encrypted_data` 得 `api_key` → 归一 endpoint → OpenAI 兼容 `POST {endpoint}` + `Authorization: Bearer`。
4. **都没有** → `503 model_not_configured` / SSE `model_not_configured`；卡片显式指定 `/responses` 或凭证解密失败 → `503 model_config_error`（诚实，不补绿）。
5. 响应携带 `model_source`（`env_override` / `local_file` / `config_center:<config_id>`），便于观测模型来源；不输出密钥。
6. **后台调用共用**：`local_llm_client`（RSI `EVO-TRIAGE` 的 sub_brain / cerebellum 调用）在无 `api_gateway` 配置中心时回落同一份本机用户模型配置（endpoint / model / api_key）；母仓有完整配置中心时保持配置中心单一真源。桌宠侧契约见 `F:\SiqqisPet\docs\ui\MODEL_CONFIG_CONTRACT.md`。

### 2.2 连仓项目视图（`projects_body.py`，契约 `docs/ui/EMBODIMENT_PROJECTS_CONTRACT.md`）

- `GET /api/siqqis/subrepos`：只拼装 `engine/config/repo_registry.json` + 最近 `engine/data/runtime/repo_pulse.json`（不现采）→ `siqqis.subrepos.v1`（缺注册表/缺快照/过期/未入快照逐项指名原因）。
- `POST /api/siqqis/subrepos/pulse`：显式运行 `engine/scripts/governance/repo_pulse.py --json`（只读探测注册表仓的 git 元数据，原子写 `repo_pulse.json`，schema `siqqis.repo_pulse.v1`）→ 返回视图 + `pulse_ran/pulse_rc/pulse_error`；失败 502 不补绿。
- `POST /api/siqqis/subrepos/{register,remove}`：与 `repo_link.py add/remove` 同一实现（写 `repo_registry.json`，只读 git 元数据；不改肢体仓文件；母仓不可移除）；错误 400 `{ok:false, code, error}`；桌宠「项目」面板经写闸门 `/api/pet/projects/{add,remove,pulse}` 消费，登记/移除后自动脉动刷新。
- `core_scheduler` 每周期追加 `repo_pulse.py --json`（`entry.repo_pulse` 记 `rc/probed_at/summary`；`executed` 含 `PATROL:repo_pulse (连仓脉动)`）。
- 快照新鲜阈值 `SIQQIS_REPO_PULSE_STALE_S`（默认 21600=6h，最小 60）；注册表是用户清单，脉动只读不改写。

### 2.3 跨项目记忆（`memory_body.py`，契约 `docs/ui/EMBODIMENT_MEMORY_CONTRACT.md`）

- 存储：`engine/database/bridges/memory_bridge.py` → 独立 SQLite `engine/data/agent_memory/memories.db`（WAL，`core_memories` 表）；不动 `siqqis_core.db`（哨兵镜像库）。
- 路由：`GET /api/siqqis/memory`（检索/列表）、`POST /api/siqqis/memory/add`（新增）、`POST /api/siqqis/memory/ingest`（markdown 只读导入；user 缺省读宿主记忆目录）、`POST /api/siqqis/memory/update`（按 id 合并字段，未知/已删 404）、`POST /api/siqqis/memory/delete`（默认软删，`hard` 物理删）；桌宠「记忆」面板经写闸门 `/api/pet/memory/{add,update,delete,ingest}` 消费（编辑/两次确认删除）。
- 对话注入：`api/llm_router.py` 的 `/api/llm/ask`（响应 `memory_used`）与 `/api/llm/think-stream`（`meta.memory_used`）按问题关键词取最多 3 条相关记忆（≤1200 字）作为 system 上下文；无命中不注入。
- 调度 PATROL-33（due 6h）：`memory_cli.py ingest --scope user --json`（宿主记忆目录只读导入），结果记 `entry.memory_mirror`。

### 2.4 知识 / 记忆生命周期总览（`knowledge_overview_body.py`，契约 `docs/ui/EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md`）

- 路由：`GET /api/siqqis/knowledge/overview`（只读聚合，不写任何数据）：`memory`（memories.db stats/软删比/最近宿主导入与新鲜度/仅软删轮转状态）+ `knowledge_graph`（kg summary/置信画像/构建新鲜度）+ `nine_d`（若存在 `engine/data/agent_memory/nine_d_memories.json` 则只读统计维度/分类/待同步；否则诚实 `available:false, reason:"not_integrated"`）+ `governance`（warnings/kg_policy/kg_coverage/memory_deleted_ratio）+ `schema=siqqis.knowledge_overview.v1`。
- 桌宠：`GET /api/pet/knowledge/overview`（桥 `getKnowledgeOverview()`）→ 知识面板「总览」tab；缺源显示未知/原因，不补 0；不自动轮转、不删除记忆。
- 说明：当前单包没有自动记忆轮转引擎（rotation.mode=`soft_delete_only`, auto_archive=false）；9D 记忆总线未随单包接入（无 nine_d_memories.json → not_integrated）。

### 2.4.1 知识图谱（`kg_body.py`，契约 `docs/ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md`）

- 构建：`engine/scripts/search/build_product_kg.py`（stdlib-only，~0.3s）→ `engine/data/{knowledge_graph.json,kg_lite.json,kg_skeleton.json,doc_index.json,kg_slices/}` + `knowledge_graph/manifest.json`；与既有 Wenpu 查询层布局兼容；`kg_confidence.py` 提供置信画像（Wenpu hotspots/coupling 消费）；`kg_preflight.py` 为产品自包含预检。
- 路由：`GET /api/siqqis/kg/summary`、`GET /api/siqqis/kg/search`、`GET /api/siqqis/kg/node?id=`、`POST /api/siqqis/kg/rebuild`（缺图诚实 `available=false`；重建失败 502）；桌宠「知识」面板经 `GET /api/pet/kg` / `GET /api/pet/kg/node`（节点详情+入出边+邻居跳转）/`POST /api/pet/kg/rebuild` 消费。
- 调度：每周期追加 `build_product_kg.py --json`（`entry.knowledge_graph` 记 `rc/built_at/counts`；`executed` 含 `PATROL:build_product_kg (知识图谱刷新)`）。

### 2.5 攻性防壁控制面与真实边界（`firewall_router.py` / `firewall/mount.py`，契约 `docs/ui/EMBODIMENT_HOME_GUARD_CONTRACT.md`）

- 读：`GET /api/siqqis/firewall/situation`（含 `arsenal` / `boundary` / `offensive_configured_*` / `capabilities` 五态 / `detector` / `stranger_attempts` / `emergency_state` / `control{...recent_actions,checks}`）与桌宠 `GET /api/pet/home-guard`（白名单归一 `siqqis.pet.home_guard.v1`，透传 `boundary/offensive_*/recent_actions/checks` 与节点五态字段）。
- 写：`POST /api/siqqis/firewall/control/confirm` → 一次性 `confirm_token`（120s，绑定完整动作，二次消费 409）→ `POST /api/siqqis/firewall/control/apply`；动作白名单 `set_weapon` / `deploy` / `deploy_full` / `teardown` / `reset_defaults` / `master_off` / `clear_master_signal`；执行走 `scripts.firewall.arsenal_toggle` 审计路径。
- 默认档位（P0）：出厂种子 `engine/config/firewall/arsenal.yaml` 仅边界盾 `eggshell.enabled: true`（`eggshell.yaml` 为 shadow 影子，只记录不拦截 + 安全头 enforce），攻性 7 项全部 OFF（合规锁）；`deploy` 补开常规 4 项 → 合计 5/8（攻性 4/7 `std`），`deploy_full` 补开 3 项主动反制（`require_king_live_auth: true`）→ 8/8（攻性 7/7 `high`），`teardown` 全关 0/8，`reset_defaults` 删运行期覆盖并清 `master_off.signal` → 回到边界影子开、攻性全关。
- 配置隔离（P0）：`firewall/paths.py` 唯一路径出口——种子 `engine/config/firewall/arsenal.yaml` 只读永不改写；运行期覆盖 `engine/data/firewall/arsenal.runtime.yaml`（原子写，缺则回落种子）；`reset_defaults` 删除覆盖文件。`firewall_router._read_arsenal` 读有效路径（runtime → seed）。
- Eggshell 真挂载（P0）：`firewall/mount.py::mount_core_firewall(app)` 在 `serve.py` 装配路由后挂载动态子类 `CoreEggshellMiddleware`（`arsenal_toggle.is_enabled("eggshell")` 门控，关则直通；异常回落直通不阻断本机 API）；CSRF 密钥取 env `EGGSHELL_CSRF_SECRET` 或自动生成 0600 `engine/data/runtime/eggshell_csrf_secret`。`eggshell.yaml` 六形态：`input_sanitizer` / `security_headers` / `csrf_guard` / `brute_force_guard` / `request_body_guard` / `ssrf_guard`；出厂 5 项 shadow + 安全头 enforce，`csrf_guard.exempt_paths` 含 `/api/`、`/healthz`。`SIQQIS_EGGSHELL=off` 为边界盾总闸。
- P1 攻性真挂载（`mount.py`）：`/api/honey/{free-login,admin/probe,bait}` 始终 include_router，路由契约稳定 37；端点按 `is_enabled("honeytrap")` 每请求判定，关闭返回 404、开启服务假响应并写 `data/firewall/honey_trap_catches.jsonl` + 统一 `attack_log.jsonl (type=honey_triggered)`；`PromptBombFooterMiddleware` 仅对 `/api/honey/*`（且 semantic_guard ∧ honeytrap 开）添加 `X-SIQQIS_CORE-PromptBomb-Probe` 标头，端点同时仅在该开关下嵌入 `HONEY_TRAP_2026_04` 弹药；`CoreDeceptionMiddleware`（`firewall/deception.py`）在 `is_enabled("deception")` 时给响应加 `X-Powered-By`/`X-Request-Id` 等伪装头、命中 `deception_banner.fake_vuln_hints()` 的假漏洞路径返回诱饵页并写 `attack_log.jsonl (type=banner_served)`。三武器均不重启热切换（config / `master_off.signal` / `SIQQIS_HONEY_TRAPS=off` / `teardown` 每请求生效）。`runtime_state` 如实报告 `honeytrap/semantic_guard/deception` 已挂载运行；`immune_learner` 未挂载 → 运行确认 0（`deploy_full` 后攻性运行确认诚实 6/7）。
- P1 统一审计：`stranger_attempts` 统计 `banner_served` + `honey_triggered`（排除 `synthetic:true`），新增 `by_type`、`recent_events`（最近 5 条）、`latest_event_ts`；`control.checks.runtime_mount` 要求 7 个核心挂载面（eggshell/detector/control_plane/observability/honeytrap/semantic_guard/deception）齐备，缺项明示。`external_edge` 保持 UNKNOWN（本机 core 只监听环回；未接 nginx/frpc 时面板不宣称公网防护）。
- 审计路径隔离：`honey_trap_registry` / `adversary_fingerprint` / deception 支持 env 覆盖 `SIQQIS_FIREWALL_ATTACK_LOG` / `SIQQIS_FIREWALL_CATCH_LOG` / `SIQQIS_FIREWALL_ADVERSARY_DIR`（测试沙箱不污染真实数据；生产默认 `engine/data/firewall/*`）。
- Detector 巡检（P0）：`core_scheduler` 每周期执行 `engine/scripts/firewall/detector.py --scan --json`，产出 `engine/data/firewall/latest_verdict.json` + `attack_log.jsonl`，调度状态记 `last_run.firewall_detector`；`firewall_router` 以 `SIQQIS_FIREWALL_DETECTOR_MAX_AGE_S`（默认 7500）判新鲜度，超龄/缺失 `unknown` 不补绿。
- 五态与档位口径：每武器给出 `configured / implemented / mounted / running / observed / data_quality / freshness`，`effective_enabled = configured ∧ implemented ∧ mounted ∧ running ∧ data_quality=ok`。顶层 `configured_*`/`posture_level` 覆盖全 8 槽（含边界盾，出厂 `configured_on=1/8`、运行确认 `posture_level=std`）；前端攻性档位使用 `offensive_configured_*`（出厂 `0/7 off`），不混报。
- 令牌：`SIQQIS_FIREWALL_ADMIN_TOKEN` 优先；未设则 core 在 `engine/data/runtime/firewall_admin_token` 按需生成 0600 本机令牌，`control.token_source` 如实报 `env` / `local_file` / `unavailable`；桌宠桥读同一来源并经写闸门 `POST /api/pet/firewall/control` 调用。
- 桌宠面板：左栏「防壁」→「攻性防壁」详情卡：边界盾 · Eggshell 分组（模式/六形态/开关）+ 攻性 7 武器 SVG 图谱（五态明细展开）+ 控制台（拆除/部署/升档/恢复出厂默认 + 核级开关）+ 敲门记录 + 应急与边界 + 运行自检 6 项与最近审计；不可达/关闭/缺 arsenal 诚实降级不画合成图。
### 2.6 轻量 ReAct 工作台（`chat_session_store.py` / `chat_context.py` / `chat_react.py` / `chat_session_router.py`）

> 本窗口完整提交链/交付/验收证据见 [窗口变更记录](../handoff/2026-12-28-chat-workbench-window.md)。

- **会话库**：独立 SQLite `engine/data/chat/chat.db`（WAL，env `SIQQIS_CHAT_DB`）；表 `chat_sessions/messages/runs/steps/approvals/todos/checkpoints/schema_migrations`。不动 `siqqis_core.db` / `memories.db`；`data/chat/actions.jsonl` 仍是系统动作审计。
- **会话 API（9 条）**：`GET/POST /api/siqqis/chat/sessions`（列表附全局 `usage` 含 `cache_tokens`）；`GET/PATCH/DELETE /api/siqqis/chat/sessions/{id}`；`GET .../messages`；`GET .../runs`；`GET/PATCH .../todos`；`POST .../compact`；`POST .../close`；`POST .../stop`；`POST /api/siqqis/chat/approvals/{id}/decide`；桌宠代理 `/api/pet/chat/sessions*`（写方法过本机写闸门，含 stop/purge）。
- **ReAct**：`chat_react.conversation_events` 接管 `/api/llm/ask` 与 `/api/llm/think-stream`；最多 8 轮/每轮 6 工具（env 可调）；捕获 DS4.1 reasoning/usage（含 cache_tokens）；单轮总超时 `SIQQIS_CHAT_TURN_TIMEOUT_S`（默认 120s）→ `waiting_continue`+检查点，客户端断流/取消 → `interrupted`；写动作入持久 `chat_approvals` 并经 `chat_approval_service` 单源执行/步骤/审计/回复（与 HTTP 决定同构）；权限仅 `readonly/standard`；只读/写工具边界沿用 P0/P1/P2，会话工具拆至 `chat_session_tools.py`。
- **上下文**：`chat_context` 装配系统提示 + 模式 + 会话摘要 + 最近消息 + 记忆 + 实时快照；预算默认 32000 tokens（`SIQQIS_CHAT_CONTEXT_BUDGET_TOKENS`），≥70% 自动本地抽取压缩（`source=local_extract`）为 `summary` + 检查点（完整消息保留）；手动 `/compact`；`/close` 生成收口/交接摘要与记忆候选（不自动写 `memories.db`）；压缩/收口/停止/权限模式变更落 `chat_session_events`。
- **工作台 UI**：对话卡片可切换 `.workbench` 三栏：左会话栏（新对话/搜索/筛选/重命名/置顶/归档恢复/软删与彻底删除两次确认/全局用量），中对话（加载更早分页/思考/动作/审批确认取消+风险/继续/停止/上下文），顶栏模式与权限选择器；右抽屉（计划待办/会话概览含缓存与事件/活动记录/交接摘要复制导出 MD/JSON + 记忆候选确认保存）。前端会话展示/交接工具拆至 `public/chat_sessions.js`。
- **持久化/恢复**：同一会话只允许一个 running run（409 `session_busy`）；启动/首次进入把遗留 `running` 标 `interrupted`；会话软删默认、`?purge=true` 彻底删且级联子表。
- 契约：[EMBODIMENT_CHAT_SESSION_CONTRACT.md](../ui/EMBODIMENT_CHAT_SESSION_CONTRACT.md) · [EMBODIMENT_CHAT_CONTRACT.md](../ui/EMBODIMENT_CHAT_CONTRACT.md)。

## 3. 环境变量（统一 `SIQQIS_*`）

| 变量 | 默认 | 含义 |
|---|---|---|
| `SIQQIS_CORE_HOME` | 本仓根（单发行包 0.5.0 起；`core_lifecycle.js` 的 `REPO_ROOT`） | 核心根（桌宠壳定位 `<home>/engine/scripts/ops/siqqis_core_supervisor.py`） |
| `SIQQIS_CORE_PORT` | `8899` | core 监听端口（仅回环） |
| `SIQQIS_CORE_URL` | `http://127.0.0.1:8899` | 客户端（桌宠桥/预检/验收）访问地址 |
| `SIQQIS_CORE_AUTOSTART` | 开 | `off/0/false/disabled/no` 关闭桌宠自动拉起 |
| `SIQQIS_CORE_PYTHON` | `pythonw.exe`/`python3` | supervisor 使用的解释器 |
| `SIQQIS_CORE_STORE_BACKEND` | supervisor 默认注入 `sqlite` | 数据桥后端 |
| `SIQQIS_CORE_STORE_DB` | `engine/data/siqqis_core.db` | SQLite 单库路径 |
| `SIQQIS_CORE_SCHEDULER` | 开 | `off` 关闭 core 后台调度 |
| `SIQQIS_CORE_SCHEDULE_INTERVAL_S` / `SIQQIS_CORE_SCHEDULER_INITIAL_DELAY_S` | `7200` / `30` | 调度周期/初始延迟 |
| `SIQQIS_REPO_PULSE_STALE_S` | `21600` | 连仓脉动快照过期阈值（秒；`subrepos` 视图 `pulse.stale`） |
| `SIQQIS_MEMORY_DB` | `engine/data/agent_memory/memories.db` | 跨项目记忆 SQLite 库路径 |
| `SIQQIS_HOST_MEMORY_DIRS` | `~/.qoder-cn/memory`、`~/.cursor/memory`、`~/.dsh/memory` | 宿主记忆候选目录（os.pathsep 分隔；只读导入，跳过 `MEMORY.md`） |
| `SIQQIS_SERVE_PROFILE` | `full`（`launch.py` 显式传参） | 剖面选择（core 由 supervisor 显式传 `--profile siqqis-core`） |
| `SIQQIS_PORT` | `8888` | 身体窗口端口（`launch.py`） |
| `SIQQIS_HOME` | `engine/` | 数据根（身体窗口/调度共用；与 `engine/data` 运行数据一致） |
| `SIQQIS_ACTIVITY_ROOT` | 本仓根 + `engine`（与 core 数据根同源） | 桌宠/活动 hook 读写的数据根（其下固定 `data/runtime/`） |
| `SIQQIS_FIREWALL_ADMIN_TOKEN` | —（未设则 `engine/data/runtime/firewall_admin_token` 按需生成 0600） | 防壁控制接口管理员令牌（仅本机；env 显式覆盖，`control.token_source` 报 `env`/`local_file`） |
| `SIQQIS_HONEY_TRAPS` | 开 | `off` 为攻性防壁总闸（高于面板控制） |
| `SIQQIS_EGGSHELL` | 开 | `off` 为边界盾 Eggshell 总闸（中间件直通） |
| `EGGSHELL_CSRF_SECRET` | —（未设则 `engine/data/runtime/eggshell_csrf_secret` 0600 按需生成） | Eggshell CSRF 守卫密钥；启动/中间件初始化时自动补齐 |
| `SIQQIS_FIREWALL_DETECTOR_MAX_AGE_S` | `7500` | 探测器判决 `latest_verdict.json` 新鲜度阈值（秒）；超龄 → `unknown` |
| `SIQQIS_FIREWALL_ATTACK_LOG` | `engine/data/firewall/attack_log.jsonl` | 防壁统一审计流路径覆盖（测试沙箱/运维；deception、honeytrap 写入，situation 读取） |
| `SIQQIS_FIREWALL_CATCH_LOG` | `engine/data/firewall/honey_trap_catches.jsonl` | 瓮城触陷明细日志路径覆盖（默认 `engine/data/firewall`） |
| `SIQQIS_FIREWALL_ADVERSARY_DIR` | `engine/data/firewall/adversary_profiles` | 敌手指纹档目录覆盖（测试隔离） |
| `SIQQIS_FIREWALL_TRUSTED_PROXIES` | — | 受信代理网段（逗号分隔；决定 `X-Forwarded-For` 是否采信，见 `firewall/identity.py`） |
| `SIQQIS_CHAT_DB` | `engine/data/chat/chat.db` | 对话工作台 SQLite 会话库（测试隔离/迁移可覆盖） |
| `SIQQIS_CHAT_CONTEXT_BUDGET_TOKENS` | `32000` | 对话上下文 token 预算（≥70% 自动压缩） |
| `SIQQIS_CHAT_MAX_ITERATIONS` / `SIQQIS_CHAT_MAX_TOOL_CALLS` / `SIQQIS_CHAT_TURN_TIMEOUT_S` | `8` / `6` / `120` | ReAct 单轮步数/工具上限/总超时（到限写检查点并发 `needs_continue`） |
| `SIQQIS_CHAT_NATIVE_TOOLS` | 开 | `off/0/false` 关闭模型原生 tools 循环（仍保留确定性只读/确认动作） |
| `SIQQIS_MODEL_ENDPOINT` / `SIQQIS_MODEL_NAME` / `SIQQIS_MODEL_API_KEY` / `SIQQIS_MODEL_PROVIDER` | — | core 内置 LLM 的**显式覆盖**（最高优先级，开发/运维用） |
| `SIQQIS_MODEL_CONFIG_FILE` | `<data_root>/model_config.json` | 本机用户模型配置路径（默认由桌宠「对话 → 模型设置」写入 `engine/data/model_config.json`） |
| `SIQQIS_MODEL_CONFIG_ID` | `config/sub_brain.py::SUB_BRAIN_CONFIG_ID` | 从 API 配置中心选定 LLM 模型卡（默认卡：`dashscope_1789791881836` / deepseek-v4.1-flash；母仓/开发态兼容） |
| `SIQQIS_MODEL_CONFIGS_PATH` / `API_GATEWAY_CONFIG_PATH` | `<storage_root>/data/gateway/configs.json` | API 配置中心模型卡文件路径 |
| `SIQQIS_GATEWAY_ENCRYPTION_KEY` / `API_GATEWAY_ENCRYPTION_KEY` | 产品/engine 根 `.env.development` → `.env.production` → `.env` → 机器指纹开发密钥 | 解密配置中心卡片 `credentials.encrypted_data`（Fernet，同上游 EncryptionService 口径） |

## 4. 数据层（SQLite 单库 + 会话库）

- 库：`engine/data/siqqis_core.db`；8 表 + 视图 `core_todos_pending`：
  `feedback_events` / `hourly_agg` / `metric_snapshots` / `daily_agg` + `core_outbox_items` / `core_evolution_suggestions` / `core_evolution_triage_events` / `core_mind_health_scores`；`_siqqis_migration_meta` 记录溯源。
- 桥：`engine/database/bridges/{feedback,metrics,rules}_bridge.py`（`SIQQIS_CORE_STORE_BACKEND=sqlite` 时走单库）。
- 表名迁移：`engine/scripts/governance/migrate_core_table_names.py`（dry-run 默认；`--apply` 先备份、事务内 `ALTER TABLE ... RENAME TO`、行数前后核对、写报告；`--update-reports` 同步迁移报告字段）。
- 哨兵：`engine/scripts/governance/siqqis_core_store_sentinel.py`（只读 `mode=ro`；`--live` 允许增长，shortfall 才 drift；缺库/缺报告 → `unknown` 不补绿）。
- **会话库（新增）**：`engine/data/chat/chat.db`（独立 SQLite WAL；会话/消息/运行/步骤/审批/待办/检查点/用量；`schema_migrations` 管版本）；与 `siqqis_core.db`、`memories.db` 分库，互不写；`install.py` 升级保留 `engine/data/` 即保留会话。
- **动作审计**：`engine/data/chat/actions.jsonl`（确认动作执行审计，超 2MB 轮转 `.1`；不记录 API Key）。

## 5. 调度与 8 条产品硬不变量

> 0.6.4 起 `core_scheduler` 在原有 8 项 + RSI 五相位之外新增 due 类后台能力（每周期按 state 时间戳判断）：guardian 单 tick（6h）、self_heal `check`（6h）、nightwatch `--once --dry-run`（24h，只观察不唤醒）、survival `snapshot_lineage --digest-only`（24h，需 `engine/data/king_evolution/lineage.jsonl`，缺失记 `no_lineage`）。单项失败只记 rc，不杀进程；状态见 `engine/data/runtime/siqqis_core_scheduler_state.json`。

`core_scheduler` 每周期（默认 7200s，初始延迟 30s）在 core 进程内执行：

1. `governance_health_check.py --quick --json`（健康快照）
2. `product_invariants_probe.py`（8 条硬不变量，**产品自包含**）
3. `feedback_analyzer.py health --days 1`（反馈健康）
4. `repo_pulse.py --json`（连仓脉动巡逻：只读探测注册表母仓/肢体仓，写 `data/runtime/repo_pulse.json`；`entry.repo_pulse` 记 `rc/probed_at/summary`）
5. due 门控：PATROL-33 宿主记忆导入（6h，`memory_cli.py ingest --scope user`）、PATROL-40 周度复盘（7d）
6. `build_product_kg.py --json`（知识图谱刷新：docs/repos/code/memory → `engine/data/{knowledge_graph,kg_lite,kg_skeleton,doc_index,kg_slices}`）
7. **收件箱周期摘要**：`outbox_body.add_item(source="digest_scheduler", dedup_key="core_digest:<UTC日>")` 写「核心周期摘要」（硬不变量/健康 rc/连仓脉动/知识图谱/RSI）；结果记 `entry.core_digest`；单发行包无旧 daemon，由 core 自己承担收件箱生产者；测试隔离：`run_cycle(state_path=<tmp>)` 默认不写真实 outbox，可注入 `outbox_writer`
8. **防壁探测器巡检**（P0）：`engine/scripts/firewall/detector.py --scan --json`（超时 60s）→ 写 `engine/data/firewall/{latest_verdict.json,attack_log.jsonl}`；结果记 `entry.firewall_detector`（`rc/verdict/data_quality/ts/suspicious_signal_count`，失败记 `error`）；`executed` 含 `PATROL:firewall_detector (防壁检测)`
9. 有界 RSI 五相位：`EVO-STEP` / `EVO-TRIAGE` / `EVO-VERIFY` / `METHOD-CADENCE` / `INTENT-METRICS`（每相位子进程，只记 rc）

状态落 `engine/data/runtime/siqqis_core_scheduler_state.json`（原子替换）；单周期异常只记 `error` 不杀进程。

`product_invariants_probe.py` 的 8 条判据（产品自包含，不依赖 dev 全检快照）：

| id | label | 判据（pass 条件） |
|---|---|---|
| `db_health` | 数据层健康 | SQLite 库可只读打开；8 张表存在且 `COUNT(*)` 可查询 |
| `disk_health` | 磁盘容量 | 数据盘可用 ≥ 512 MiB 且 ≥ 1% |
| `state_file_split` | 状态文件单源 | DB/状态/锁/治理目录均在 `engine/data` 内；若设 `SIQQIS_HOME`/`SIQQIS_STORAGE_ROOT`/`SIQQIS_DATA_ROOT` 须解析到 `engine/` 或 `engine/data/` |
| `declared_path_resolvable` | 声明路径可解析 | `siqqis.plugin.json` 声明的 `entry`/`ui_path`/`install`/`adapter_docs` 及核心运行时文件（serve/siqqis_core_router/supervisor/sentinel/brand/invariants/budget 配置）全部存在 |
| `routes_subset` | 路由⊆能力注册 | core 剖面路由集合 == 契约 47 条（无缺、无多；含会话/审批 9 条、始终挂载 `/api/honey/*` 3 条与知识生命周期总览 1 条） |
| `monitoring_blind_spots` | 可观测覆盖 | 调度 state 存在、≤24h、`cycles≥1`、`last_run.executed` 含 3 项核心步骤 + RSI 五相位、`rsi` 五键可读（另可含 repo_pulse / KG / core_digest） |
| `feedback_system` | 反馈回路健康 | `feedback_events` 可读且行数 > 0 且最新 `created_at` ≤ 30 天 |
| `agent_sovereignty` | 主权与边界 | supervisor 默认监听回环（`--host default 127.0.0.1`）、单实例锁 owner alive、数据根无越界覆盖 |

状态规则：全 pass → `pass`；任一 fail/error → `fail`；配置缺失/无法解析 → `unknown`。`core_scheduler` 记录 `probe_rc`（`pass`/`unknown` → 0，`fail` → 1）。

## 6. 生命周期与监督器

- `engine/scripts/ops/siqqis_core_supervisor.py`：原子单实例锁（`engine/data/runtime/siqqis_core_supervisor.lock`）→ 拉起 core 子进程（`-m siqqis_core.api.serve serve --profile siqqis-core`，注入 `SIQQIS_CORE_STORE_BACKEND=sqlite` / `SIQQIS_CORE_STORE_DB`）→ 轮询 `/healthz` → 子进程退出自动重启（默认上限 3 次）→ 干净收尾删锁。
- 第二实例同锁启动 → 非零退出并报告 owner pid/port；被活进程占用不抢占。
- 崩溃恢复验收：杀 core 子进程后 supervisor 约 0.5s 重启、约 3s 恢复 `healthy`。

## 7. 启动入口

### 7.1 桌宠壳（主运行路径，`F:\SiqqisPet`）

单发行包（0.5.0）：core 内嵌于本仓 `engine/`，`launcher.env` 出厂态不写任何本机绝对路径；`core_lifecycle.js` 在 `SIQQIS_CORE_HOME` 未设时默认 `REPO_ROOT`（本仓根），活动根默认 `<repo>/engine`（`main.js` 与 `pet_activity_hook.py`/`install_hook.py` 同源）。Electron 主进程在 `whenReady` 检查 `/healthz`，未起则拉起 `<home>/engine/scripts/ops/siqqis_core_supervisor.py`，退出时收尾；`embodiment_bridge.js` 经 `/api/siqqis/*` 消费 core；所有消费面不可达报 `unavailable` 不装 `connected`。

### 7.2 宿主插件 / 身体窗口入口（本仓 `launch.py`）

`python launch.py` 的 0.4.1 行为：

1. 确保 core 8899 在线（先查 `/healthz`；未起则 detached 启动本仓 supervisor，等待健康；端口被非本仓进程占用 → 明确报错，不抢杀）；
2. 启动身体窗口 `8888`（UI + 身体/成长/聊天投影 + 公共数据面，`/api/siqqis/health` 报 core 在线状态）；
3. 不再启动 `8099` 生命守护进程；窗口退出不终止 core（core 独立存活）；
4. 单实例：身体窗口用命名锁 `siqqis-ui`；core 由 supervisor 单实例锁保证。

| 变量 | 默认 | 含义 |
|---|---|---|
| `SIQQIS_PORT` | `8888` | 身体窗口端口 |
| `SIQQIS_CORE_PORT` | `8899` | core 端口（`launch.py` 拉起 supervisor 时透传） |
| `SIQQIS_NO_CORE_SERVICE` | 空 | 开发用：不自动拉起 core（只起窗口） |
| `SIQQIS_ALLOW_FOREIGN_CORE` | 空 | 开发用：允许 attach 非本仓 core |

### 7.3 运维 CLI 与宿主接线（0.6.3 新增）

- `python scripts/siqqis_ops.py verify|repair|reset-state|smoke-test`：新机自检 / 安全修复 / 运行态重置 / 最小烟测（不监听端口）；契约见 [OPERATIONS_CLI_CONTRACT](../ai/OPERATIONS_CLI_CONTRACT.md)。
- 安装引导：`install.py` 成功后生成 `START_HERE.md` / `ONBOARDING_PROMPTS.md` / `ONBOARDING_PROFILE.template.json` / `init_session.{ps1,sh}`；`ONBOARDING_PROFILE.json` 永不被覆盖。
- 宿主接线：`scripts/hooks/sync_root_host_pack.py` 把 `engine/.qoder` 投影到工作区根 `.qoder`（生成的 settings 指向 `engine/.qoder/hooks/`），并调用 `engine/scripts/config/mcp_ssot_sync.py` 生成 `.mcp.json` / `.qoder/mcp.json`；`scripts/install_git_hooks.py` 一键装 `.githooks/pre-commit`。
- 桌宠为唯一界面：**8888 Admin/身体窗口与 8099 控制台 Web UI 不是桌宠必需**，不再作为缺项（见升级计划 U-10/U-08）。

## 8. 验收门禁

- `python scan_purity.py --include-engine`：tracked 文本/路径零违禁词（含扫描器正负对照 `--self-test`）。
- `python -m unittest tests.test_chat_session_store tests.test_chat_react -q`（会话库 7 项 + 会话 API/ReAct 12 项（含超时/取消/停止/缓存用量/事件））；`python -m unittest tests.test_firewall_runtime -q`（8 项）：P0 运行期覆盖/种子只读/reset_defaults/Eggshell 挂载与门控 + P1 瓮城/语义/伪装挂载、关闭 404、热切换、统一审计、重启持久化；`tests/test_core_digest.py` 含 detector 调度步骤。
- `python -m unittest tests.test_knowledge_overview -q`（3 项）：总览聚合（记忆/图谱/调度/9D/治理）、缺源诚实、置信候选告警。
- `python scripts/verify_engine.py`、`python -m unittest discover -s tests -q`、`python scripts/release_check.py`（版本/测试/worktree/payload/purity/payload-audit/release）。
- `python scripts/siqqis_release_preflight.py`（7 项：health / route_surface / store_sentinel / scheduler_freshness / single_instance / resource_budget / backup_restore）。
- `python scripts/siqqis_release_acceptance.py`（8 项：core_loopback / pet_connected / forbidden_ports_closed / resource_budget / backup_restore / honest_failure / single_instance / scheduler_freshness）。
- `npm test`（node:test 桥/契约单测）、`npm run test:home-guard`（防壁交互真机门）、`npm run test:panels`（项目/记忆/知识面板全生命周期真机门）、`npm run test:ui`（布局/改名/B5d）。
- `scheduler_freshness` 在 0.4.1 起额外要求：`product_invariants_probe` 的 `invariants` 为 `pass` 且 `failed=0`。

## 9. 不做 / 边界

- 不随产品下发 dev 治理面（全量治理检查、星图/知识图谱 dev 面板、30 个 dev 面板、旧 pg/daemon/admin/guardian）。
- 不把 core 代码复制进桌宠壳；壳只做 Electron 窗口 + 本机代理 + 消费桥。
- 不在仓库/日志/用户面回显本机路径与内部代号；品牌词由 `scan_purity` 双档（默认/`--include-engine`）把关。
