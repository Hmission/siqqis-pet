# 轻量 ReAct 工作台 · 窗口变更记录与交接（2026-12-28）

> 窗口类型：从对话全量工具链到轻量 ReAct 自我管理工作台的完整迭代 + 审计整改 + UI 收敛 + DSH 0.4.0 对照观察
> 基线：`F:\SiqqisPet` @ v0.6.1 · 本窗口最终提交：`93a520a`（文档提交另记）
> 关联：[REACT_SELF_MANAGEMENT_PLAN.md](../design/REACT_SELF_MANAGEMENT_PLAN.md) · [EMBODIMENT_CHAT_SESSION_CONTRACT.md](../ui/EMBODIMENT_CHAT_SESSION_CONTRACT.md) · [EMBODIMENT_CHAT_CONTRACT.md](../ui/EMBODIMENT_CHAT_CONTRACT.md) · [全链路复查报告](../audit/REACT_WORKBENCH_FULL_AUDIT_2026-12-28.md) · [CHANGELOG.md](../../CHANGELOG.md)

## 1. 结论

- 桌宠对话窗已升级为**轻量 ReAct 自我管理工作台**：SQLite 会话库、多会话、ReAct 引擎、持久审批单源、停止/超时/取消、模式/权限选择、事件审计、上下文压缩/收口/交接、左右栏折叠与会话 `⋯` 操作菜单。
- 审计报告列出的 **P0/P1/P2 已全量整改并在实机/真机/发布门复验**；文档与代码口径统一为 **core 47 路由（44 数据 + 2 LLM + `/healthz`）**、`chat.workbench` 已登记 `organ_manifest.json` 且 `core_routes` 双向校验。
- 本窗口未推送远端；保留了旧 `/api/pet/chat/history`、`/api/chat/*` 兼容端点至 0.7.0（见契约 §8 退场表）。

## 2. 本窗口提交链

| 提交 | 内容 |
|---|---|
| `584a54d` | 单包对话全量能力 P0 系统快照 / P1 只读工具 / P2 受控确认动作 + `actions.jsonl` 审计 |
| `c04ab83` | 轻量 ReAct 自我管理工作台 W0–W4：`chat_session_store/chat_context/chat_react/chat_session_router`、SQLite `chat.db`、工作台 UI、持久审批、上下文压缩/收口 |
| `e1c21fc` | 方案文档品牌中立修正 |
| `9e0f2c5` | 路由面契约按唯一路径统计（46 条基线） |
| `218a3b8` | **审计 P0/P1/P2 全量整改**：`chat_approval_service` 单源、停止/超时/取消、移除假 `autonomous`/死 goal-plan、会话事件/全局用量/cache、分页/导出/记忆候选/彻底删除、拆 `chat_session_tools.py`/`chat_sessions.js`、清理 rich 分支/旧 history UI 回退、manifest/星图/`audit_release`/契约/测试同步 |
| `07bcf9a` | 对话顶栏布局收敛 + 移除顶部常驻说明行（窄窗只留标题/连接态/会话标题 + 工作台/模型设置/关闭） |
| `93a520a` | 工作台左右栏可独立折叠（`☰`/`☷` + localStorage）、会话行 `⋯` 下拉操作卡片（重命名/置顶/归档恢复/软删/彻底删除）、会话搜索扩到思考与工具步骤；同步计划 §10 DSH 0.4.0 观察 |

## 3. 本窗口交付清单

### 3.1 后端 / 数据
- `chat_session_store.py`：SQLite WAL、schema v2（移除 `goal_json/plan_json`、新增 `chat_session_events`、`cache_tokens`/`global_usage`、全文会话搜索覆盖标题/摘要/正文/思考/工具步骤、软删/purge、会话锁/恢复、审批过期）。
- `chat_approval_service.py`：审批唯一入口；stream 确认/取消与 HTTP `/approvals/{id}/decide` 同构执行/步骤/审计/回复；写动作唯一经 `chat_approvals`。
- `chat_react.py`：ReAct 8 轮/6 工具、reasoning/usage、总超时（`SIQQIS_CHAT_TURN_TIMEOUT_S` → `waiting_continue`+检查点）、断流/取消 → `interrupted`（终态不可覆盖）、readonly 拒写、确定性兜底。
- `chat_session_router.py`：工作台 9 条路径（sessions CRUD、messages/runs/todos/compact/close/stop、approvals decide）；全局 `usage`、事件列表、`stop`、`purge`。
- `chat_session_tools.py`：会话 3 读 + 6 写工具（`session_status/session_search/usage_status`、`session_plan/session_handoff/session_compact/session_close/session_rename/session_archive`），工具总数 17 读 + 18 写 = 35。
- `chat_tools.py`：移除内存 pending 台账；会话工具拆出；白名单/审计边界不变。
- `llm_router.py`：删除死代码旧事件路径；解析 `prompt_cache_hit_tokens`/`cached_tokens` → `cache_tokens`。
- `chat_context.py`：自动/手动压缩检查点、收口/记忆候选、事件集中写；本版摘要明确 `local_extract`。
- `starmap_query.py`：单包无 `data/starmap` 时从 `organ_manifest.json` 生成产品图谱。

### 3.2 桌宠壳 / 前端
- `apps/pet/main.js`：`/api/pet/chat/sessions*` 与 `/approvals/*/decide` 写闸门代理（含 stop/purge）。
- `apps/pet/embodiment/embodiment_bridge.js`：会话桥函数（含 `chatSessionStop`）。
- `apps/pet/public/index.html` + `chat.css`：
  - 工作台三栏；左右栏顶栏 `☰`/`☷` 独立折叠并持久化；收口/交接自动展开右栏；
  - 每行会话 `⋯` 向下展开操作卡片（重命名/置顶/归档恢复/删除/彻底删除，两次确认）；
  - 顶栏窄窗收敛、移除说明行；模式/权限/上下文/模型芯片仅工作台展开显示；
  - 停止按钮、加载更早、审批取消/风险/有效至、交接摘要复制/导出 MD/JSON、记忆候选确认、全局用量/近期事件。
- `apps/pet/public/chat_client.js` + `chat_sessions.js`：会话/审批/流式/停止/分页/导出/折叠/菜单逻辑；展示与交接纯工具拆 `chat_sessions.js`；移除无消费者 rich 分支与旧 history 回退。

### 3.3 文档 / 能力登记 / 门禁
- 新增：[全链路审计报告](../audit/REACT_WORKBENCH_FULL_AUDIT_2026-12-28.md)、[本窗口记录](2026-12-28-chat-workbench-window.md)、[EMBODIMENT_CHAT_SESSION_CONTRACT.md](../ui/EMBODIMENT_CHAT_SESSION_CONTRACT.md)。
- 更新：[REACT_SELF_MANAGEMENT_PLAN.md](../design/REACT_SELF_MANAGEMENT_PLAN.md)（实施记录 + §10 DSH 0.4.0 观察）、[EMBODIMENT_CHAT_CONTRACT.md](../ui/EMBODIMENT_CHAT_CONTRACT.md)、[CORE_RUNTIME.md](../design/CORE_RUNTIME.md)、[SINGLE_RELEASE_PACKAGE.md](../design/SINGLE_RELEASE_PACKAGE.md)、[ORGAN_MASTER_TREE.md](../design/ORGAN_MASTER_TREE.md)、[CAPABILITY_MATRIX.md](../design/CAPABILITY_MATRIX.md)、[PET_INTERACTION_AUDIT.md](../ui/PET_INTERACTION_AUDIT.md)、`organ_manifest.json`（`chat.workbench` + `core_routes` 47 条）、README、CHANGELOG、INDEX 及 4 份子契约路由数。
- 门：`tests/test_organ_manifest.py` 增加 `core_routes` 双向校验 / `chat.workbench` 登记 / starmap 回退；`scripts/audit_release.py` 改为审 core manifest 双向 + 桌宠工作台面；`test/chat_embodiment.check.mjs` 扩到 39 PASS。

## 4. 验收证据（本窗口）

| 类别 | 证据 |
|---|---|
| Python | `npm run test:core` → **129 OK**（含会话库 8 项、ReAct/API 12 项、工具 10 项、manifest 6 项） |
| Node | `npm test` → **82 pass** |
| 静态/门禁 | `npm run verify` PASS、`npm run verify:core` PASS、`python scan_purity.py --include-engine` 0 命中、`python scripts/audit_release.py` PASS、`python engine/scripts/governance/starmap_query.py summary` PASS |
| Electron 真机 | `npm run test:chat` → **39 PASS**；`test:panels` 16 PASS、`test:ui` PASS、`test:home-guard` PASS |
| 实机 | core `routes=47`、桌宠 connected；会话创建/模式权限事件/只读拒写/持久审批取消/真实模型工具回合（usage 含 cache）/分页/stop/compact/close handoff/purge 全通过；测试会话已 purge（0 sessions）；证据 `single_release_0.6.1_remediation_live.json` |
| 调度/预检 | `core_scheduler --once` invariants 8/8；`siqqis_release_preflight.py --json` 7/7；`siqqis_release_acceptance.py --json` 8/8 |
| 发布 | `release:check` PASS；默认包 2357 files / sha256 `cef2317e…`，无资产包 2244 files / sha256 `588728ee…`（93a520a 后重建）；证据 `single_release_0.6.1_package_remediation.json` |

## 5. 边界 / 未做 / 回滚

- **未推送远端**；未改动 `siqqis_core.db`/`memories.db` schema、防壁配置、`actions.jsonl` 语义。
- **不照搬 DSH 0.4.0**：多目录工作区、插件/Cordis/子代理体系、破坏性运行时接口迁移、检查点替换全部历史、辅助模型分任务与排队消息恢复均暂不引入；仅采纳折叠栏/`⋯`菜单/全文搜索方向（详见计划 §10）。
- **兼容退场**：`chat_tools` 内存 pending、`goal/plan` 字段、`_expanded` rich 分支、旧 history UI 回退已删除；`/api/pet/chat/history` 与 `/api/chat/*` 端点保留至 0.7.0。
- **回滚**：`chat.db` 独立文件；旧 `/api/llm/*` 入口保留；各业务提交可按 git revert 回退；备份 `engine/data/chat/chat.db` 可还原会话。
- **复跑**：见 README「验证与发布门」；实机证据保存在本机同步备份目录的 `evidence/` 下（单包证据 JSON：`single_release_0.6.1_remediation_live.json` / `single_release_0.6.1_package_remediation.json`）。
