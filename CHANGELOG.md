# Changelog

本项目更新日志，格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 与语义化版本。

## [0.6.5] - 2026-12-30（升级计划 0.6.5 波次：legacy 8888/8099 口径清理 + 宿主声明收束）

- **U-08 legacy 口径清理**：`CORE_RUNTIME` §7.2 改为「可选 legacy 入口（8888，非桌宠必需）」；`CAPABILITY_MATRIX` 生命服务标 `retired`、身体窗口标 `optional`；README / install.md 统一口径「桌宠不需要 8888，8099 控制台不随产品提供」；`launch.py` docstring 标 legacy；`engine/run*.bat|sh`、`run-siqqis_core-admin.*`（修正 .sh 8100→8888）、`run-king-*`、`smoke-king-console.*`、`stop.*` 全部加 `[LEGACY]` 标注；`siqqis.plugin.json` `service_port` 8888→8899。
- **U-09 宿主声明收束**：`siqqis.plugin.json` 新增 `host_support`（Qoder=完整 / DSH=仅活动 hook / Cursor=仅 payload+T2 / generic=payload）；README 宿主表改为「安装 / 投影与门禁 / 状态」矩阵；`adapters/{qoder,cursor,generic,README}.md` 重写为桌宠优先并移除 8888 主入口指引；`HOOK_INSTALL_CONTRACT` §05 宿主能力表同步。
- **Release 发行**：GitHub Release `v0.6.5`（tag 指向 0.6.5 提交）；形象包资产 `siqqis-petpacks-0.6.5.tar.gz` = 0.6.2 同一 19 包内容（sha256 `23aa4b6e…`，未变更）；README/install/START_HERE 版本引用同步。
- **自述文档同步**：README（0.6.5 徽章 / 调度新任务 / 157 测试 / 宿主门禁包规模 / 文档表 / 快速开始第 6 步 / English Overview）、`docs/APP_INTRO_COPY.md` v2.5、`quickstart.json`（0.6.5 + routes=47 + 5 项新能力 + Release 资产）、`package.json`/`siqqis.plugin.json` 描述与 capabilities、`ORGAN_MASTER_TREE` 现役口径、`docs/INDEX` 同步。
- **测试**：新增 `tests/test_legacy_surface.py`（plugin 端口/host_support、legacy 脚本标注、adapters 无 8888 主入口、文档口径断言）；全套 unittest / npm test / purity / release_check 7/7。

## [0.6.4] - 2026-12-30（升级计划 0.6.4 波次：调度接线 + SOP 精选 + 缺件补齐 + 规则回迁）

- **U-03 后台周期能力接线**：`core_scheduler` 新增 due 类周期任务 —— guardian 单 tick（6h）、self_heal 体检（6h）、nightwatch 只读观察（24h，`--once --dry-run`）、survival 血缘快照（24h，有 `lineage.jsonl` 才跑，否则记 `no_lineage`）；状态落 `engine/data/runtime/siqqis_core_scheduler_state.json`，单项失败只记 rc 不杀进程；修 `snapshot_lineage.py` / `watchman.py` / `guardian_loop.py` 直接运行时的 engine 路径自举。
- **U-05 运行向 SOP 精选**：新增 `docs/sop/` 8 份（启动运维 / 守护自愈 / 备份恢复血缘 / 攻性防壁 / 记忆知识思考 / 门禁专工主权 / MCP / 索引）+ `docs/QUICK_START.md` + `docs/TROUBLESHOOTING.md`；`docs/INDEX.md` 挂入口。
- **U-06 缺件补齐**：补回 `siqqis_core/mcp_servers/kg_wenpu_server.py`、`scripts/search/kg_wenpu/{rag_service.py,rag_index_refresh.py}`、`scripts/governance/chain_verify.py`（品牌中立 + 去个人路径）；`mcp_ssot_sync.py` 已于 0.6.3 落地。
- **U-07 规则与旧专工评估**：从旧版全量包精选回迁 50 条运行向规则到 `engine/.qoder/rules/*.md`（治理 / 调试 / 浏览器 / 代码卫生 / 证据 / Git / TDD / 前端性能等，品牌中立）；旧 4 个旧控制台专用专工评估结论=由现有专工与 ops CLI 覆盖，不重复恢复（映射写入升级计划）。
- **打包修复**：`payload_scope.py` 排除 `agent-transcripts`（运行期会话转录，忽略目录曾被载荷扫描误收 240MB）；`tests/test_host_pack.py` 增断言。
- **测试**：新增 `tests/test_scheduler_wiring.py`、`tests/test_missing_scripts.py`；全套 unittest / npm test / purity / release_check 7/7。

## [0.6.3] - 2026-12-30（升级计划 0.6.3 波次：安装引导 + 运维 CLI + 宿主接线）

- **U-01 安装引导体验**：重写 `engine/scripts/siqqis_core_experience_init.py` 为桌宠版（`--target-root`，生成 `START_HERE.md` / `ONBOARDING_PROMPTS.md` / `ONBOARDING_PROFILE.template.json` / `init_session.{ps1,sh}`；既有 `ONBOARDING_PROFILE.json` 永不覆盖）；`install.py` 安装后自动调用并在 `--json` 回报 `guided_init`。
- **U-02 运维 CLI**：新增 `scripts/siqqis_ops.py`（`verify` / `repair` / `reset-state --yes` / `smoke-test`；`--json` / `--root` / `--dry-run`）；`reset-state` 只清运行态白名单，保留 chat/agent_memory/model_config/firewall/数据库/配置。
- **U-04 宿主接线**：新增 `scripts/hooks/sync_root_host_pack.py`（`engine/.qoder` 投影到根 `.qoder` + settings 路径改写 + 调 MCP 生成）；`engine/scripts/config/mcp_ssot_sync.py`（SSOT 18 项 → `.mcp.json` / `.qoder/mcp.json`，`check` 对账）；`.githooks/pre-commit` + `scripts/git_precommit_gate.py` + `scripts/install_git_hooks.py`；补 5 个中性命令卡到 `engine/.qoder/commands/`；`install.py` 安装后自动接线。
- **文档**：新增 `docs/ai/OPERATIONS_CLI_CONTRACT.md`；更新 `LEGACY_CAPABILITY_UPGRADE_PLAN` 执行清单、`CORE_RUNTIME` §7.3、`SINGLE_RELEASE_PACKAGE`、`HOOK_INSTALL_CONTRACT` §10、`docs/INDEX`；`install.py` 回执改为 core 8899 口径。
- **测试**：新增 `tests/test_ops_cli.py`、`tests/test_git_hooks.py`；扩展 `tests/test_host_pack.py`、`tests/test_install.py`；全套 `release_check` 7/7、unittest、npm test、双端 purity 0。

## [0.6.2] - 2026-12-30（宿主门禁包：专工 + 守卫 + 契约随包）

- **宿主门禁包随包**：新增 `engine/.qoder/`（不随母仓，独立发行）：`agents/`（30 专工定义，补齐 `can`/`yu-yan` 与注册表 30 一致）、`hooks/`（22 守卫 + `_qoder_batch.py`/`_guard_runner.py`/`_dsh_runner.py`/`hooks_label_map.json`；按宿主接线策略剔除 OneTake-MVP 业务专属 4 守卫与 `browser-lease-guard`）、`rules/`（核心 10 件：L1 宪法/治理/元规则/人格/主体接续/验收门/状态主权/Maya 回归/指南针/数据 NAS）、`skills/`（69 技能卡）、`settings.json`（17 条守卫接线）。
- **契约**：新增根 `AGENTS.md`（Tier1 骨架：§0 心智三步 → gate → route → 执行 → return、身份锁、自闭环三铁律、门禁协议、记忆单写口、收尾协议、漂移防御、NSSM 安全）与 `engine/AGENTS.md`（引擎工作区指针）；全量品牌中立化（三禁词 0 命中）。
- **注册表**：`agent_router_registry.py` 28→30（补 `can`/`yu-yan`，个人路径去标识），`skill_path` 全部指向 `.qoder/skills/<id>/SKILL.md`。
- **安装入口**：`scripts/hooks/install_hook.py` 新增 `--guards`（读 `engine/.qoder/settings.json` 模板，改写为 `--python` 绝对路径写入宿主设置；幂等；仅 `qoder`，`dsh` 明确拒绝不猜格式；报告 `guards.added/skipped/wired`）。
- **打包门对齐**：`payload_scope.py` 放行 `engine/.qoder/**`（其它 `.qoder` 仍私域）并随包 `AGENTS.md`；`audit_payload.py` 私域路径正则对 `engine/.qoder/` 放行；`package.mjs` 必含 `AGENTS.md` 与 `engine/.qoder/settings.json`；`engine/config/hook_settings_manifest.json` 同步为随包 settings 同源（`render_hook_settings --check` 17 条通过）。
- **测试**：新增 `tests/test_host_pack.py`（契约/专工×技能×规则齐全、接线脚本存在、payload/audit 放行、`--guards` 写入与幂等、`dsh --guards` 拒绝）。
- **官方形象包 Release 发行**：19 个官方形象包（去 `.bak-v*` 备份，约 386MB）打 `siqqis-petpacks-0.6.2.tar.gz` 挂 GitHub Release `v0.6.2`；`ASSETS_LICENSE` §二 改为公开可下载体验/运行、禁止商用/转售/二次分发/训练、保留其他权利；README/install.md 补下载与解压路径；`cursor-driver` 注册表补 `skill_path`。
- **脱敏与凭据门**：补齐个人路径（本机用户名/私有项目目录/内网 IP/旧域名）→ 占位符；删除 `engine/.qoder/skills/test-falcon/` 下 15 个内置明文数据库口令的临时脚本（SKILL.md 未引用）；修复 14 条指向母仓 `docs/` 但包内不存在的相对链接；`scan_purity.py` / `scripts/scan_purity.mjs` / `scripts/audit_payload.py` 新增明文凭据 URL 检测（`scheme://user:password@host` 命中即 FAIL，占位符 `<user>:<password>` 不误报）。

## [0.6.1] - 2026-12-28（审计 P0/P1/P2 整改）

- **审批单源**：新增 `chat_approval_service.py`（SQLite `chat_approvals` 单源）；`chat_react` 与 `chat_session_router.decide_approval` 统一执行/步骤/审计/回复；移除 `chat_tools` 内存 pending 台账；新增 `POST /api/siqqis/chat/sessions/{id}/stop`。
- **停止/超时/取消**：`chat_react` 总超时（`SIQQIS_CHAT_TURN_TIMEOUT_S` 默认 120s → `waiting_continue`+检查点）、客户端取消/断流 → `interrupted`（终态不可覆盖）、前端停止按钮（abort + `/stop`）。
- **权限/模式**：移除假能力 `autonomous`（仅 `readonly|standard`）；顶栏模式/权限选择器 PATCH 生效并落事件；`interrupted` 不可被迟到完成覆盖。
- **生命周期与 UI**：新会话事件表 `chat_session_events`（created/title_updated/pinned/status/mode/permission/compacted/closed/stopped）；移除 `goal_json/plan_json` 死字段；消息分页「加载更早」；交接摘要复制/导出 MD/JSON；记忆候选确认写记忆库；审批条取消/风险/有效至；彻底删除（二次确认 purge）；全局用量含 `cache_tokens`。
- **工具**：新增 `session_search`/`session_handoff`；会话工具拆至 `chat_session_tools.py`（17 读/18 写=35）；前端展示/交接工具拆 `public/chat_sessions.js`；移除无消费者 `_expanded` 富视图与旧 history 回退。
- **能力/星图/门**：`organ_manifest.json` 新增 `chat.workbench`/`core_routes`（47 条双向校验），`starmap_query.py` 回退 organ_manifest，`audit_release.py` 改为审 core manifest 双向 + 桌宠工作台面；文档口径同步 47 路由/44 数据/129 py/39 chat PASS。
- **验证**：`npm run test:core` 129 OK、`npm test` 82 pass、`npm run test:chat` 39 PASS、`audit_release.py` PASS、`starmap_query summary` PASS；其余门禁/实机/打包见当轮证据。

- **窗口记录**：新增 `docs/handoff/2026-12-28-chat-workbench-window.md`（提交链/交付/验收证据/兼容退场/DSH 0.4.0 观察），同步 INDEX、计划、会话契约、CORE_RUNTIME 与审计报告。
- **对话顶栏与说明行（UI 修复）**：顶栏拆为「标题/连接态/会话标题 + 核心操作」，窄窗仅保留 工作台/模型设置/关闭，模式/权限/上下文/模型芯片移到工作台展开后显示；状态/标题不再被挤压换行；移除顶部常驻的模型费用/写入说明行（未配置模型引导条与审批风险提示保留）。

- **工作台侧栏/会话操作（UI 迭代，对照 DSH 0.4.0）**：工作台左右两栏顶栏 `☰`/`☷` 独立折叠并持久化；每行会话操作收进 `⋯` 下拉操作卡片（重命名/置顶/归档恢复/删除/彻底删除，两次确认保留）；侧栏/`session_search` 搜索扩展到思考与工具调用记录；同步契约/计划 §10 DSH 0.4.0 观察（会话全文搜索、停止后排队恢复、辅助模型、多目录等采纳边界）。

## [0.6.1] - 2026-12-26

### 追加（2026-12-28 · 轻量 ReAct 自我管理工作台）

- **会话库**：新增 `engine/siqqis_core/src/siqqis_core/services/siqqis/chat_session_store.py`（SQLite `engine/data/chat/chat.db`：sessions/messages/runs/steps/approvals/todos/checkpoints/schema_migrations；单写者/会话锁/软删+purge/审批过期/用量）；新增 `chat_context.py`（上下文预算/本地摘要/检查点/收口/记忆候选）与 `chat_react.py`（ReAct 8 轮/每轮 6 工具、DS4.1 reasoning/usage 捕获、持久审批、继续/取消/会话锁、确定性兜底）。
- **路由/API**：新增 `chat_session_router.py` 8 条路由（`/api/siqqis/chat/sessions*` + `/api/siqqis/chat/approvals/{id}/decide`，core 38→46）；`chat_body.py` 历史/append/poll 切到新库并透传新 SSE 字段；桌宠 `main.js` 新增 `/api/pet/chat/sessions*` 写闸门代理；`embodiment_bridge.js` 新增会话桥函数。
- **工具**：`chat_tools.py` 增 `session_status`/`usage_status` 只读 + `session_plan`/`session_compact`/`session_close`/`session_rename`/`session_archive` 受控写（共 16 只读 / 17 受控）。
- **前端工作台**：对话面板新增工作台开关（三栏）：左会话栏（新对话/搜索/进行中/已归档/重命名/置顶/归档恢复/两次确认删除）、右抽屉（计划待办/会话概览/活动记录 + 整理上下文/交接摘要/收口）、顶栏会话标题/上下文芯片；`chat_client.js` 支持 SSE `meta/session/context/approval/thinking` 新字段与会话切换；保持旧单会话接口兼容。
- **文档**：新增 `docs/ui/EMBODIMENT_CHAT_SESSION_CONTRACT.md`、`docs/design/REACT_SELF_MANAGEMENT_PLAN.md`；更新 `EMBODIMENT_CHAT_CONTRACT.md`、`CORE_RUNTIME.md`（46 路由 + 会话库）、`SINGLE_RELEASE_PACKAGE.md`、`PET_INTERACTION_AUDIT.md`、`README.md`、`INDEX.md`。
- **测试**：新增 `tests/test_chat_session_store.py`（6 项）、`tests/test_chat_react.py`（8 项）；Python 118 OK、Node 82、`test:chat` 29 PASS、`verify`/`verify:core` PASS、`release:check` 7/7、route 契约同步 46。

### Added
- **攻性防壁交互控制面（核心 + 桥 + 桌宠）**：`firewall_router.py` 增本机管理员令牌自动生成（env `SIQQIS_FIREWALL_ADMIN_TOKEN` 优先 → `<core_home>/engine/data/runtime/firewall_admin_token` 0600 按需生成）与 `control.status` 扩展（`auth/confirm_ttl_sec/token_source`）；`embodiment_bridge.controlFirewall()` 走 core `confirm → apply` 两段式（Bearer + 120s 一次性 confirm_token）+ `getHomeGuard()` 扩展白名单归一（`arsenal/detector/stranger/emergency/control`）；主进程 `POST /api/pet/firewall/control`（写闸门）。
- **桌宠「防壁 → 攻性防壁」面板重做**：左栏「家门」更名「防壁」、详情卡标题「攻性防壁」（托盘同步）；新增 SVG 布防图谱（中心 `x/y ON` + 兵器/伪装/技能反制三瓣 + 8 武器节点，点击开关）、档位步进（拆除 `teardown` / 部署 `deploy` / 升档 `deploy_full`）、核级开关（`master_off` / `clear_master_signal`）、二次确认条（取消/Esc 不发请求）、令牌来源与不可用诚实降级、无 arsenal 不画合成图。
- **项目面板全生命周期**：core `/api/siqqis/subrepos/{register,remove}`（与 `repo_link.py` 同一实现；母仓不可移除）+ 桥 `registerProject/removeProject` + 主进程 `/api/pet/projects/{add,remove}`（写闸门）；面板新增登记表单（路径/id/显示名/kind/tier，Enter 提交）与每行两次点击「移除」（5 秒复位），登记/移除后自动脉动刷新，错误码中文原样展示。
- **记忆面板全生命周期**：`memory_bridge.update_memory` / `delete_memory` 调整（已软删再删返回 False）；core `/api/siqqis/memory/{update,delete}` + 桥 `memoryUpdate/memoryDelete` + 主进程 `/api/pet/memory/{update,delete}`（写闸门）；面板新增表单类型/标签、每条「编辑」预填→「更新记忆」+「取消编辑」、「删除」两次点击确认（默认软删）。
- **知识图谱节点详情**：桥 `getKgNode()` + 主进程 `GET /api/pet/kg/node`；面板结果行可点 → 节点元信息 + 出边/入边（关系/邻居类型/标签/总数）+ 邻居连续跳转 + 关闭详情（Esc 同步）。
- **文档**：新增 `docs/ui/PET_INTERACTION_AUDIT.md`（全量面板交互矩阵 + 本轮修复 + 保留只读/CLI 边界 + 验收门）；重写 `EMBODIMENT_HOME_GUARD_CONTRACT.md`；更新 `EMBODIMENT_PROJECTS/MEMORY/KNOWLEDGE_GRAPH_CONTRACT.md`、`CORE_RUNTIME.md`、`SINGLE_RELEASE_PACKAGE.md`、`ORGAN_MASTER_TREE.md`、`organ_manifest.json`、`EMBODIMENT_CAPABILITIES_ROADMAP.md`、`UI_EXPOSURE_AUDIT.md`、`INDEX.md`、`install.md`、`README.md`、`quickstart.json`、`APP_INTRO_COPY.md`（路由 27→34、测试数 77 py / 81 node、面板交互说明）。

### Changed
- core 路由 27→34：+ `firewall/control/{status,confirm,apply}`、`subrepos/{register,remove}`、`memory/{update,delete}`；契约数字同步到 `tests/test_core_profile.py`、`tests/test_llm_router.py`、`tests/test_product_kg.py`、`scripts/siqqis_release_preflight.py`、`engine/scripts/governance/product_invariants_probe.py`。
- 桌宠 `scripts/verify.mjs` 增补防壁/项目/记忆/知识新路由顺序与 DOM/接线 needle；`test/ui_layout.check.mjs` 增 B5d（防壁改名/开合/确认条）；`package.json` 增 `test:panels`。

### Fixed
- 记忆列表渲染时处于请求忙碌态导致「编辑/删除」按钮永久置灰：改为仅当前编辑项禁用，命中由 handler 防重入。
- 攻性防壁控制台当前档位显示与档位名称统一（拆除/部署/升档）。
- **攻性防壁部署按钮不切换修复（用户实测反馈）**：根因＝面板档位/图谱读取运行态 `effective_on`，单包 core 未挂载防壁中间件导致永远 0；且种子 `arsenal.yaml` 全开使 `deploy` 实际改 0 项。修复＝situation/bridge 新增 `configured_on/configured_total/configured_posture_level`（已部署配置）与运行确认分层展示；种子 `arsenal.yaml` 默认全关；`honeytrap/semantic_guard/deception` 加 `require_king_live_auth: true`，`deploy` 启用常规 5 项（configured 5/8 `std`）、`deploy_full` 升档 8/8 `high`、`teardown` 0/8 `off`；core `serve.py` 如实注入在岗的 `control_plane` + `observability` 运行态（其余未挂载运行确认保持 0，不假报生效）；前端控制台/图谱/结论改用 configured 状态并在节点与文案区分「已部署 / 运行确认」；单测与真机门补 deploy/deploy_full 切换断言（真机 24 PASS），实机经桌宠写闸门实测 deploy→deploy_full→teardown 后配置原样恢复。
- **攻性防壁视觉可读性优化**：三主题新增 `--surface-solid` 实色表面，卡片/内层块/档位按钮/确认条/芯片全部改为不透明实色（不再让宠物背景透出）；布防图底板固定深色高对比，重新排布为顶部 7 武器横排 + 左/右下分类枢纽，8 个节点标签 14px 无重叠、不越界；移除重复的图谱标题；当前激活档位禁用态保持满不透明；探测器 `file_missing` 原因中文化。

### 新增测试与门（`0.6.1`）
- `tests/test_firewall_control.py`（本地 token/env、401/422、confirm→apply 六动作、409 失配/过期/复用）；`tests/test_repo_pulse.py` 增 register/remove；`tests/test_core_memory.py` 增 update/delete/34 路由；`tests/test_core_profile.py` 34 路由。
- `test/embodiment_home_guard.test.js` 扩展归一/控制面；`test/embodiment_bridge.test.js` 增 register/remove/update/delete/getKgNode/关闭态；`test/home_guard_embodiment.check.mjs` 升交互真机门（24 PASS，含部署/升档切换与视觉可读性断言）。
- 新增 `test/panel_lifecycle.check.mjs`（`npm run test:panels`，14 PASS：写闸门 403 + 项目登记移除 + 记忆编辑删除 + 知识节点详情/邻居跳转）。

### 追加（0.6.1 第二轮：功能逐项过一遍）
- **攻性防壁去冗余**：移除顶部「结论」卡片；态势摘要/verdict 收入头部芯片 `#homeguard-verdict`，探测器读数并入「敲门记录」；主体保持 图谱/控制台/敲门记录/应急与边界 四块。
- **成长页重构（结构化 + 可视化 + 交互）**：5 张指标卡（成长通道/技能树/思维框架/上下文增益/演化）；技能树进度环（percentage 缺失不伪造）、思维框架节点/关系/使用条形图、上下文与演化统计块；新增「刷新」按钮 + 每卡「查看口径/收起口径」展开明细（aria-expanded）；`PET_EMBODIMENT` 态与 warming/缺测诚实文案保留。
- **对话可用性修复**：`chat_body.py` SSE error 事件优先读 `error or message`（此前 `model_not_configured` 被吞成「错误」）；`chat_client.js` 中文化 `model_not_configured/model_config_error/llm_unavailable`；对话面板在未配置模型时显示引导条 +「去配置模型」按钮（点击关闭对话并打开模型面板，聚焦 API Key 输入）；修复 `test/chat_embodiment.check.mjs` 自指品牌断言（旧写法把新品牌「硅炁」当禁词）。
- **邮件恢复生产者**：`core_scheduler` 每周期写入收件箱「核心周期摘要」（source=`digest_scheduler`，按日 dedup；含硬不变量/健康 rc/连仓脉动/知识图谱/RSI 五相位；失败诚实入 `entry.core_digest` 不致命）；新增 `tests/test_core_digest.py`；收件箱空态提示「收件箱已连接，暂无来信。核心调度每周期会自动投递摘要。」。
- **提示音无声根因修复**：`pet_sfx.readNumber()` 对 localStorage 缺键 `Number(null)=0` → 默认音量恒为 0；改为缺失/空串回落 fallback（0.35）；声音页新增音量滑杆、百分比、试听按钮与 `siqqisSfx.preview()`；`ui_layout` A9/A2b 增默认音量>0、滑杆/试听断言。
- **全局面板实色**：三主题 `--surface-card` 改为不透明实色（`#0d1320` / `#ffffff` / `#1d0c10`），所有面板卡片不再透出宠物背景；测试/文档统计刷新（77 py / 81 node；test:growth 10 / test:chat 16 / test:home-guard 24 PASS）。

### 追加（0.6.1 第三轮 · 防壁 P0：默认档位澄清 + 配置隔离 + Eggshell 真挂载 + Detector 巡检 + 五态自检）

- **默认档位澄清（合规锁）**：出厂 `arsenal.yaml` 仅边界盾 `eggshell.enabled: true`（`eggshell.yaml` 默认影子 shadow：只记录不拦截，安全头 enforce），攻性 7 项全部 OFF；面板拆分为「边界盾 · Eggshell」与「攻性防壁（7 项）」，攻性档位只看 `offensive_configured_*`；顶层 `configured_*`/`posture_level` 覆盖全 8 槽并文档说明，不混报。
- **配置隔离**：新增 `siqqis_core/firewall/paths.py`（seed/runtime/effective 三出口）；`arsenal_toggle.py` 写运行期覆盖 `engine/data/firewall/arsenal.runtime.yaml`（原子写），种子 `engine/config/firewall/arsenal.yaml` 只读永不改写，读时 runtime → seed 回落；新增动作 `reset_defaults`（删覆盖 + 清 `master_off.signal`，审计 `RESET_DEFAULTS`）。
- **Eggshell 真挂载**：新增 `siqqis_core/firewall/mount.py`（`mount_core_firewall`），在 `serve.py` 装配动态子类 `CoreEggshellMiddleware`，按 `arsenal_toggle.is_enabled("eggshell")` 门控（`SIQQIS_EGGSHELL=off` 或配置关则直通）；启动/中间件初始化自动补齐 0600 `engine/data/runtime/eggshell_csrf_secret`（env `EGGSHELL_CSRF_SECRET` 优先）；`eggshell.yaml` `csrf_guard.exempt_paths` 放行 `/api/` 与 `/healthz`；`runtime_state` 如实上报 `eggshell/detector/control_plane/observability` 在岗。
- **Detector 巡检**：`core_scheduler` 每周期执行 `engine/scripts/firewall/detector.py --scan --json`（60s 超时），写 `engine/data/firewall/{latest_verdict.json,attack_log.jsonl}`，调度状态记 `last_run.firewall_detector` 与 `PATROL:firewall_detector`；`firewall_router` 以 `SIQQIS_FIREWALL_DETECTOR_MAX_AGE_S`（默认 7500s）判新鲜度。
- **五态 + 自检 + 审计**：situation/arsenal 每武器新增 `configured/implemented/mounted/running/observed/data_quality/freshness`；新增 `boundary` 块（mode/六形态）与 `offensive_*` 聚合；`control` 新增 `checks`（6 项：arsenal_config/eggshell_config/eggshell_secret/detector_verdict/runtime_mount/control_token）与 `recent_actions`（toggle.log 最近 10 条）；`_control_status` 之前未接收 runtime_state 的签名缺陷同步修复。
- **桌宠面板**：`renderHomeguard` 增边界盾分组卡（模式 chip/六形态 chip/开关）、攻性 7 节点图谱（排除 eggshell）+ `<details>` 五态明细 8 行、控制台显示 `当前：X · 攻性已部署 a/7 · 运行确认 b/b` +「恢复出厂默认」按钮、控制台下方运行自检 n/m + 重新自检 + 自检芯片 + 最近审计；`embodiment_bridge` 白名单透传 `boundary/offensive_*/recent_actions/checks` 与节点五态字段。
- **测试**：新增 `tests/test_firewall_runtime.py`（4 项：出厂默认/运行期隔离与 reset/Eggshell 挂载门控与 enforce/detector 步骤）；`tests/test_core_digest.py` 增 detector 调度断言；`test/embodiment_home_guard.test.js` 与 `test/home_guard_embodiment.check.mjs` 升 P0 断言（24 PASS）。核心单测 **82 OK**；实机经桌宠写闸门实测 `deploy` → 攻性 4/7 std（覆盖生成/seed 不变）→ `deploy_full` → 7/7 high → `reset_defaults` → 0/7 off（覆盖删除/seed 不变），证据 `single_release_0.6.1_p0_runtime_live.json`。
- **文档**：更新 `EMBODIMENT_HOME_GUARD_CONTRACT.md`、`CORE_RUNTIME.md`（§2.5/§3/§5/§8）、`SINGLE_RELEASE_PACKAGE.md`、`PET_INTERACTION_AUDIT.md`、`README.md`、`install.md`、`ORGAN_MASTER_TREE.md`、`organ_manifest.json`、`EMBODIMENT_CAPABILITIES_ROADMAP.md`、`INDEX.md`。

### 追加（0.6.1 第四轮 · 防壁 P1：攻性武器真挂载 + 敲门审计 + 诚实外沿）

- **瓮城 Honeytrap 真挂载**：`honey_trap_endpoint.build_router()` 始终挂载到单包 core `/api/honey/{free-login,admin/probe,bait}`，路由契约 34→37（同步 `test_core_profile` / `test_llm_router` / `test_core_memory` / `test_product_kg` / `preflight` / `product_invariants_probe` / 文档）；端点在 `is_enabled("honeytrap")` 关闭时返回 404 且零审计，开启时返回假响应；`honey_trap_registry` 触陷同时写 `honey_trap_catches.jsonl` 与统一 `attack_log.jsonl` 的 `honey_triggered` 事件；日志/指纹目录支持 env 隔离（`SIQQIS_FIREWALL_ATTACK_LOG` / `SIQQIS_FIREWALL_CATCH_LOG` / `SIQQIS_FIREWALL_ADVERSARY_DIR`）。
- **语义守卫 SemanticGuard 真挂载**：`PromptBombFooterMiddleware` 挂载且需 `semantic_guard ∧ honeytrap` 均开才给 `/api/honey/*` 响应加 `X-SIQQIS_CORE-PromptBomb-Probe`；诱饵端点仅在该开关下嵌入 `HONEY_TRAP_2026_04` 弹药（关闭时只返回普通假响应，不污染业务响应）。
- **伪装层 Deception 真挂载**：新增 `siqqis_core/firewall/deception.py`（替代单包缺失的 `human_review.web_ui.middleware.deception_banner`）：`is_enabled("deception")` 时给响应加 `X-Powered-By`/`X-Request-Id` 等伪装头，命中 `deception_banner.fake_vuln_hints()` 路径（`/.env`/`/.git/config`/`/wp-login.php`/`/admin`/`/server-status`/`/debug`）返回诱饵页并写 `banner_served` 审计；`mount.py` 按 Eggshell 最外层、Deception → PromptBomb → 路由 顺序挂载。
- **热切换**：三武器每请求按 `is_enabled` 判定；`teardown` / `master_off.signal` / `SIQQIS_HONEY_TRAPS=off` 立即生效，无需重启；`SIQQIS_EGGSHELL=off` 只熄边界盾。`runtime_state` 如实报 `honeytrap/semantic_guard/deception` 已挂载；`immune_learner` 仍未挂载（`deploy_full` 后攻性运行确认 6/7）。
- **敲门审计增强**：`situation.stranger_attempts` 合并统计 `banner_served` + `honey_triggered`（排除 synthetic），新增 `by_type` / `recent_events`（最近 5 条）/ `latest_event_ts`；`control.checks.runtime_mount` 要求 7 个核心挂载面齐备并明示缺项；bridge 白名单透传；面板「敲门记录」新增来源分布与「最近敲门明细」，「控制台」审计区新增「最近敲门审计」；边界盾/控制台说明加入「仅本机环回 · 外沿（nginx/frpc）未观测，不宣称公网防护」。
- **测试**：`tests/test_firewall_runtime.py` 扩到 8 项（P1 4 项：挂载与关闭 404、开启与审计聚合、语义门控+热熄灯、重启持久化）；`test/embodiment_home_guard.test.js` 与 `test/home_guard_embodiment.check.mjs` 增 P1 归一/渲染断言；核心单测 **86 OK**；实机无害环回探针证据 `single_release_0.6.1_p1_runtime_live.json`（关闭 404 → deploy_full 后探针 200/弹头/假 env/伪装头 → stranger 3 次 by_type/recent_events → reset_defaults 回出厂；探针记录已还原）。
- **文档**：更新 `EMBODIMENT_HOME_GUARD_CONTRACT.md`、`CORE_RUNTIME.md`、`SINGLE_RELEASE_PACKAGE.md`、`PET_INTERACTION_AUDIT.md`、`README.md`、`install.md`、`quickstart.json`、`ORGAN_MASTER_TREE.md`、`organ_manifest.json`、`EMBODIMENT_CAPABILITIES_ROADMAP.md`、`EMBODIMENT_*_CONTRACT.md`、`INDEX.md`、`APP_INTRO_COPY.md`（路由 37 / 测试 86 / P1 说明）。
- **暂缓**：P2 母仓高级治理（周演练/反追踪三签/predictive drift/correlation feedback 专页）不进默认发行包。

### 追加（0.6.1 第五轮 · 侧边栏治理：对话合并模型 + 知识合并记忆/图谱 + 生命周期总览 + 分组排序）

- **对话 + 模型合并**：移除独立左栏「模型」入口与 `#model-panel`；`#chat-panel` 头部新增 `#model-state-chip` + `#chat-model-toggle`，模型表单内嵌 `#chat-model-settings`。未配置模型时打开对话自动展开设置、显示引导条、禁用输入与发送按钮（自然无法对话）；保存成功后折叠恢复输入；清除配置重新展开并禁用；`chat-open-model` 改为面板内展开聚焦；`/api/pet/model-config` 与 `model_config.json` 不变。
- **知识 + 记忆合并**：移除独立「记忆」「知识」入口与 `#memory-panel`/`#kg-panel` 浮层；新增 `#rail-knowledge` → `#knowledge-panel` 三 tab（总览 / 记忆 / 知识图谱），记忆 CRUD/导入与图谱检索/重建/节点详情能力全部保留；底层仍是 `memories.db` + 派生 KG 两库分离，不混写。
- **生命周期总览（P0-B）**：新增 core `GET /api/siqqis/knowledge/overview`（路由契约 37→38，同步 `test_core_profile`/`test_llm_router`/`test_core_memory`/`test_product_kg`/preflight/invariants/文档）+ 桌宠 `GET /api/pet/knowledge/overview` + 桥 `getKnowledgeOverview()`；总览展示记忆池（scope 环图/类型条/软删/宿主导入新鲜度/轮转）、知识图谱（节点/关系条/置信口径与覆盖/构建新鲜度）、生命周期流（宿主导入→记忆库→图谱→9D）、治理健康告警；缺源/9D 未接入（`not_integrated`）诚实显示不补 0；仅只读，不自动轮转/删除。
- **工坊改名**：左栏「AI 工坊」→「工坊」（面板/aria/tooltip 同步；内部 `#workshop` id/路由不变），与「形象」相邻。
- **左栏排序与分组**：13 个功能入口精简为 11 个并按四组排列 —— 日常（待办/邮件/对话）· 守护（防壁/成长）· 本地资产（项目/知识）· 外观与创作（形象/工坊/主题/声音）+ 底部锁定/隐宠；组间分隔线。
- **测试与文档**：新增 `tests/test_knowledge_overview.py`（3 项：聚合/缺源/置信告警）；`test/embodiment_bridge.test.js` 增 `getKnowledgeOverview`；`test/panel_lifecycle.check.mjs` 更新为知识合一面板 16 PASS；`test/chat_embodiment.check.mjs` 更新内嵌模型 16 PASS；`test/ui_layout.check.mjs` 更新左栏顺序/工坊/知识三 tab；核心单测 **89 OK**、`npm test` **82 pass**；新增 `docs/ui/EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md`，同步 README/install/quickstart/CORE_RUNTIME/SINGLE_RELEASE_PACKAGE/ORGAN_MASTER_TREE/organ_manifest/APP_INTRO_COPY/CHAT/MODEL/MEMORY/KG 契约/交互盘点/UI 暴露审计/roadmap/INDEX。

### 追加（0.6.1 第六轮 · 桌宠前端卡片文案去开发术语）

- **修复对话内粘贴 API Key 消失**：`renderModelStatus` 每次状态刷新都执行 `modelApiKeyEl.value = ""`，而对话打开期间轮询/重开会反复调用 → 用户粘贴的 Key 被清空。改为状态刷新只更新芯片/提示/占位符，**永不改写 API Key 输入值**；模型/地址/服务类型仅在打开设置时预填（`fillForm`），成功保存后才清空 Key；新增 `test/chat_embodiment` 回归断言「粘贴后刷新/重开对话值保留」。

- 全面扫描并清理用户可见卡片中的开发遗留文案（详见 `docs/ui/PET_UI_MICROCOPY_AUDIT.md`）：防壁去 OWASP/CSRF/SSRF/Eggshell/127.0.0.1/nginx/frpc/影子模式/运行确认/五态/自检/审计日志/master_off/signal/令牌 TTL，改为「边界盾 / 防护图谱 / 防护控制 / 访问记录」「全部关闭/常规防护/全面防护」「紧急关闭/恢复防护/恢复默认」「仅监测/运行中/已开启」；成长去「口径/来源 observation/不伪造」改为「查看详情/收起详情」；知识总览去 memories.db/派生索引/9D 总线/置信口径/rc/not_due 等改为用户语言并中文映射类型/关系；记忆/图谱去宿主记忆/项目 id/note/出边入边/belongs_to/id/CLI 命令；项目去母仓/肢体/head/原始 kind·tier/CLI 命令；对话/模型去 Base URL/Provider/SIQQIS_CORE_HOME/模型面板；待办/邮件/工坊/状态胶囊/小宠卡同步清理。
- 后端 API/schema/内部 ID 与契约不变；新增 `docs/ui/PET_UI_MICROCOPY_AUDIT.md`（按卡片对照表），同步 `EMBODIMENT_HOME_GUARD_CONTRACT.md` UI 节、`docs/INDEX.md`、`README.md`、verify/package 必含清单。
- 测试同步：`test/home_guard_embodiment.check.mjs` 增「无开发术语」断言；`test/growth_embodiment` / `test/panel_lifecycle` / `test/chat_embodiment` / `test/ui_layout` / `test/e2e_clean_boot` / `test/situation_embodiment` / `test/todos_embodiment` 更新文案断言；82 node / 89 py / verify / lint 全绿。

## [0.6.0] - 2026-12-26

### Changed
- **README 首页重写（v2.1 方案）**：以「硅炁 · 住进桌面的硅基生命伙伴」为定位；新增「她是什么 / 不是什么」「一生命 · 多窗口/多 IDE/多项目 架构图」「具身与器官映射表」「四类具身感知通道」「8 条设计理念」「能力边界矩阵（已可用/部分可用/预览/未开放·已登记/不做）」「English Overview」；更新快速开始与验证门实测数字（27 路由 · 70 py tests · 73 node tests · preflight 7/7 · acceptance 8/8）；补齐三支柱（项目连仓 / 跨项目记忆 / 知识图谱）与 12 个左栏面板说明；双许可（壳 MIT + 引擎 BUSL-1.1）与诚实边界同步。
- **配套设计文档口径对齐**：`docs/design/CYBER_LIFE_MODEL.md` v1.1（I2 改为 core 8899 取代 8099、I3/I7/I8、生命周期、M1/M2 现状）；`docs/design/ORGAN_MASTER_TREE.md` 增 0.6.0 现役口径并更新生命本体/身体窗口/模型/连仓/记忆/知识图谱器官；`docs/design/organ_manifest.json` v0.6.0（核心服务、项目连仓、跨项目记忆、知识图谱、模型面板状态与路由）；`docs/ui/EMBODIMENT_CAPABILITIES_ROADMAP.md` 增 0.6.0 单发行包注记与三支柱索引；`docs/APP_INTRO_COPY.md` v2.0 新定位与 GitHub 字段。
- 版本统一 0.6.0（`.version` / `siqqis.plugin.json` / `package.json` / `CHANGELOG`）。

### Added
- 真机面板截图（演示数据，不暴露本机路径与个人记忆）：`docs/assets/preview/panel-projects.png`、`panel-memory.png`、`panel-knowledge.png`（项目 / 记忆 / 知识三面板，560×760）。

## [0.5.0] - 2026-12-26

### Added
- **单发行包（0.5.0）· 一个包即全部服务**：把硅炁核心（`engine/`、`ui/`、`social/`、`adapters/`、`install.py`、`launch.py`、核心脚本/测试/设计文档）并入本仓，本仓成为对外唯一发行包（桌宠前端 + 内嵌硅炁核心），不再单独区分外部核心目录/路径。许可合并说明见 `NOTICE`（桌宠壳 MIT；引擎 BUSL-1.1 见 `engine/LICENSE`）。
- **路径默认值单源（不写死本机路径）**：`core_lifecycle.js` 的 `SIQQIS_CORE_HOME` 未设时默认本仓根（`REPO_ROOT`，自动找到 `engine/scripts/ops/siqqis_core_supervisor.py`）；桌宠壳 `main.js` 与活动 hook（`pet_activity_hook.py` / `install_hook.py`）的 `SIQQIS_ACTIVITY_ROOT` 默认 `<repo>/engine`；`launcher.env` 去掉本机绝对路径。
- **打包器单发行包口径**：`scripts/package.mjs` 清单 = `git ls-files` tracked 文件 + 未跟踪形象资产（按 `--no-assets/默认/--all-assets` 裁剪），必含件覆盖核心运行时/脚本/契约/测试；禁止运行期数据、密钥、备份、`node_modules`、`__pycache__` 入包。
- **安装与连仓契约**：重写 `install.md`（装到哪 `D:\siqqis` / 怎么装 / 模型 Key / 三态验证 / 连仓 / 升级回滚卸载 / 失败处理）；新增 `docs/design/SINGLE_RELEASE_PACKAGE.md`；更新 `quickstart.json`、`README.md`、`docs/design/CORE_RUNTIME.md`。
- **母子连仓 CLI**：新增 `engine/scripts/governance/repo_link.py`（`add/list/remove/check`；首次 add 自动种子母仓、肢体只登记身份 + 只读 git 证据、原子写、拒绝 BOM/NUL；`--registry` 可指定表）+ `tests/test_repo_link.py`。
- **核心门脚本**：`npm run test:core` / `verify:engine` / `verify:core` / `release:check`；`verify.mjs` 增单发行包接线静态门（`launcher.env` 无本机绝对路径、`core_lifecycle` 默认本仓根、hook/main 活动根默认 `<repo>/engine`）；`release_check.py` 版本闸加入 `package.json`；`bump-version.py` 同步 `package.json`。
- **测试隔离**：各 Electron 测试 harness 显式 `SIQQIS_CORE_AUTOSTART=off`；`test/core_lifecycle.test.js` 覆盖默认本仓根 / 缺失 supervisor / `autostart=off` 降级。
- **文档同步**：`docs/ui/MODEL_CONFIG_CONTRACT.md`、`docs/ai/HOOK_INSTALL_CONTRACT.md` 路径与活动根口径更新；`docs/RELEASE_PLAN.md`、`docs/design/INSTALL_MATRIX.md`、`docs/design/CAPABILITY_MATRIX.md`、`docs/DESKTOP_PET_PLAN.md` 加历史/取代横幅；`docs/INDEX.md` 增核心文档索引。
- **连仓脉动巡逻 + 桌宠「项目」面板（W3-a）**：新增 `engine/scripts/governance/repo_pulse.py`（只读探测注册表母仓/肢体仓 git 元数据 → `engine/data/runtime/repo_pulse.json`，schema `siqqis.repo_pulse.v1`，不改写注册表）；`core_scheduler` 每周期跑脉动并记 `entry.repo_pulse`（`executed` 增 `PATROL:repo_pulse (连仓脉动)`）；core 新增 `GET /api/siqqis/subrepos` 与 `POST /api/siqqis/subrepos/pulse`（18→20 路由，视图 `siqqis.subrepos.v1`，缺/过期/未入快照逐项指名）；桌宠新增左栏「项目」面板 + `/api/pet/projects`（读）+ `/api/pet/projects/pulse`（写闸门现采）+ 契约 `docs/ui/EMBODIMENT_PROJECTS_CONTRACT.md`；新增 `tests/test_repo_pulse.py` 与 bridge 测试。
- `F:\siqqis` 旧独立核心仓已按大王授权删除（删除前 bundle 备份 `siqqis_final_ca63053.bundle`，所有引用已由本仓承接）。
- **跨项目记忆（用户记忆 / 项目记忆，W3-b）**：新增 `engine/database/bridges/memory_bridge.py`（独立 SQLite `engine/data/agent_memory/memories.db`，`core_memories` 表，WAL；不动哨兵镜像库）+ `engine/scripts/agent/memory_cli.py`（list/search/add/ingest/delete/stats）；core 新增 `GET /api/siqqis/memory`、`POST /api/siqqis/memory/add`、`POST /api/siqqis/memory/ingest`（20→23 路由，视图 `siqqis.memory.v1`）；宿主记忆目录（`~/.qoder-cn/memory` 等）只读导入（跳过 `MEMORY.md`/`.bak`，stable_id 幂等）；`core_scheduler` PATROL-33 改为 `memory_cli ingest --scope user`（due 6h）；`/api/llm/ask` 与 `/api/llm/think-stream` 按关键词自动注入最多 3 条相关记忆（`memory_used`）；桌宠新增左栏「记忆」面板 + `/api/pet/memory` + `/api/pet/memory/add` + `/api/pet/memory/ingest`（写闸门）+ 契约 `docs/ui/EMBODIMENT_MEMORY_CONTRACT.md`；新增 `tests/test_core_memory.py`。
- **知识图谱（产品自包含，W3-c）**：新增 `engine/scripts/search/build_product_kg.py`（docs/repos/code/memory → `engine/data/{knowledge_graph.json,kg_lite.json,kg_skeleton.json,doc_index.json,kg_slices/}` + manifest；与 Wenpu 查询层布局兼容，stdlib-only）；`engine/scripts/search/kg_confidence.py`（置信画像，供 Wenpu hotspots/coupling）；`engine/scripts/search/kg_preflight.py` 重写为产品自包含预检；core 新增 `GET /api/siqqis/kg/summary`、`GET /api/siqqis/kg/search`、`GET /api/siqqis/kg/node`、`POST /api/siqqis/kg/rebuild`（23→27 路由）；`core_scheduler` 每周期刷新图谱（`entry.knowledge_graph`）；桌宠新增左栏「知识」面板 + `/api/pet/kg` + `/api/pet/kg/rebuild`（写闸门）+ 契约 `docs/ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md`；新增 `tests/test_product_kg.py`。
- 历史 0.4.x 未发布内容保留于本版本下方（原 `[Unreleased]` 分组）：

### Added
- 治理分状态胶囊移到顶部居中：`.dw-capsule` 改 `left:50%` 水平居中 + `top:24px`（避开左上 rail 与顶部三点拖窗）；`situation_embodiment` 真机门补位置断言（top=24、水平偏移 0px）。
- 具身桥 W9 · 品牌统一 + 中文映射 + 复用原聊天客户端：可见品牌统一「硅炁」（胶囊/芯片/空态/提示/托盘/角色）；待办摘要与来源英文词中文映射（Spot-check→代码抽检、skip→跳过、high→高、spot_check_trace→代码抽检等）；修复女仆皮肤旧 `#chat-panel` 整层规则导致聊天卡片后出现「第二层 UI」（改为只作用 `.chat-card`）；恢复桌宠原 `chat_client.js/chat.css` 并改接 `/api/pet/chat/stream` 写闸门 + 新增 `GET /api/pet/chat/history` 只读代理，保留 Markdown/思考折叠/工具状态/确认条/会话续聊；`history` 只带前轮；失败文案中文化。
- 具身桥 W8 · 暴露面收口 + 家门防壁（攻性防壁摘要）：左栏具身入口收口为 待办/邮件/对话/家门/成长（精简三分块）；态势大面板撤下 → `#dw-capsule` 状态胶囊一句话（治理分/失败数/心跳）；撤下记忆/复盘（rail·面板·`/api/pet/mind`·`/api/pet/evolution`·桥函数四件同删，留 8899 控制台）；`/api/pet/situation` 退役；新增 `getHomeGuard()` + `GET /api/pet/home-guard`（`siqqis.pet.home_guard.v1`，读 `/api/siqqis/firewall/situation`，缺测 null 不补 0）+ `capabilities.home_guard`；家门面板三块（结论/敲门记录/应急与边界，全中文标签）；契约 `docs/ui/EMBODIMENT_HOME_GUARD_CONTRACT.md`，门 `npm run test:home-guard`；`verify` 加负向回潮守卫。`PET_EMBODIMENT=off` 与 1.0 六入口不变。
- 桌宠前端全量中文标签 + UI 暴露面审计：具身各面板新增统一 `ZH_TEXT` 映射（九链中文名/状态/新鲜度/心律·脑电/事件类型/来源/专工 ID/原因码），可见英文枚举全部中文化（`已连硅炁`、`已实测`、`已失效`、`α 波`、`次/分`、`未知`等）；消息正文/路径等上游原文保留。新增 `docs/ui/UI_EXPOSURE_AUDIT.md`（卡片清单 × 该看/不该看分级 × 母仓能力映射矩阵：攻性防壁/星图等未映射现状与建议）。
- 具身桥 W7 · 成长（只读）：`embodiment_bridge.js` 新增 `getGrowth()`（只读 `/api/siqqis/observation` 的 `growth` 通道：技能树/思维框架/上下文增益/演化；`/api/siqqis/growth` 已退役不走）；`GET /api/pet/growth`；聚合快照 `capabilities.growth`；左栏「成长」+ 面板（四分块 + 通道状态 + 共振「未就绪」如实说明）+ 托盘入口；契约 `docs/ui/EMBODIMENT_GROWTH_CONTRACT.md`，门 `npm run test:growth`。
- 具身桥 W6 · 对话/指令（受控）：`embodiment_bridge.buildChatPayload()`（message ≤4000、history ≤24 条净化、session_id 白名单）；`POST /api/pet/chat/stream`（写闸门 + 透传母仓 `/api/siqqis/chat/stream` compact SSE，客户端断开销毁上游）；左栏「对话」+ 面板（成本/副作用告知、流式气泡、状态行、停止、Enter 发送）+ 托盘入口；契约 `docs/ui/EMBODIMENT_CHAT_CONTRACT.md`，门 `npm run test:chat`。
- 具身桥 W5 · 治理交互/复盘（只读）：`embodiment_bridge.js` 新增 `getEvolution()`（并发只读 `/api/siqqis/evolution/loop-status` + `/evolution/stats` + `/evolution-timeline`；主源 loop 失败→unavailable，stats/timeline 字段级降级）；`GET /api/pet/evolution`；聚合快照 `capabilities.evolution`；左栏「复盘」+ 面板（闭环九段健康 / 演化统计 / 近期时间线）+ 托盘入口；契约 `docs/ui/EMBODIMENT_EVOLUTION_CONTRACT.md`，门 `npm run test:evolution`。
- 具身桥 W4 · 记忆/会话（只读）：`embodiment_bridge.js` 新增 `getMind()`（并发只读 `/api/siqqis/session-memory` + `/api/siqqis/mind-full`；主源 mind-full 失败→unavailable，session 失败字段级降级；空态 `no_data_yet` 如实透传；上下文利用缺测为 null 不写 0%）；`GET /api/pet/mind`；聚合快照 `capabilities.mind`；左栏「记忆」+ 面板（今日会话/待兑现承诺/身份漂移/并行会话/上下文利用/MR 违规）+ 托盘入口；契约 `docs/ui/EMBODIMENT_MIND_CONTRACT.md`，门 `npm run test:mind`。
- 具身桥 W3 · 待办/审批（演化待决策）：`embodiment_bridge.js` 新增 `getTodos()`（只读 `/api/siqqis/evolution/pending` 归一）与 `decideSuggestion(id, action)`（`accept`/`reject`，id 白名单校验）；`GET /api/pet/todos`、`POST /api/pet/todos/decide`（写闸门）；聚合快照 `capabilities.todos`；左栏「待办」+计数徽章 + 面板（两段式确认：接受/拒绝→确认条→确认；接受仅记录审批不自动执行；失败保留条目）；契约 `docs/ui/EMBODIMENT_TODOS_CONTRACT.md`，门 `npm run test:todos`。
- 具身桥 W2 · 体征/治理态势：`embodiment_bridge.js` 新增 `getSituation()`（并发只读母仓 `/api/siqqis/skyeye` + `/api/siqqis/vitals`；skyeye 主源失败→unavailable，vitals 失败字段级降级为 null 带 `vitals_reason`，不造 0）；`GET /api/pet/situation`（`siqqis.pet.situation.v1`）；聚合快照 `capabilities.situation`；左栏「态势」入口 + 治理分小标 + 态势面板（治理分 / 九链 / 体征 / 守护 / 桥 / 热点）+ 托盘入口；契约 `docs/ui/EMBODIMENT_SITUATION_CONTRACT.md`，路线图 `docs/ui/EMBODIMENT_CAPABILITIES_ROADMAP.md`，门 `npm run test:situation`。
- 具身桥 W0 + 收件箱/邮件 W1：新增 `apps/pet/embodiment/embodiment_bridge.js`，经本机回环代理母仓 siqqis 收件箱（`/api/siqqis/outbox*`），三态诚实（`connected/unavailable/disabled`，不可达时 counts=null 不报 0），`PET_EMBODIMENT=off` 可整体关闭；`SIQQIS_CORE_URL` 默认 `http://127.0.0.1:8899`。左栏新增「邮件」入口与未读徽章、粉色信纸收件箱面板（待查看/自动归档、三项计数、读信、已读回信、全部已读、恢复归档、SSE 透传 + 15s 轮询兜底、新信冒泡首载静默）。契约见 `docs/ui/EMBODIMENT_INBOX_CONTRACT.md`，门 `test/embodiment_bridge.test.js` + `npm run test:inbox`。
- 宿主动作消息日志：`pet_activity_hook.py` 新增 `pet_activity_messages.jsonl`（记录 event/message/tool/session/cwd/command-preview/error，凭据脱敏，600 行或 512KB 滚动），用于定位 IDE 工具调用失败与优化执行链路；原状态协议不变。
- 插件市场上架包：DSH 独立插件仓 `Hmission/dsh-siqqis-pet`（`apply(ctx)` + connect/report/status 工具与生命周期状态同步）；Qoder 插件源码、ZIP、16:9 展示图与自测报告；千问办公 Skill 与 WorkBuddy Skill+Hook 备包。
- GitHub 开源首发准备：README 增加界面预览区（7 张截图 + 4 段演示视频，位于 `docs/assets/preview/`）；补齐仓库链接与克隆地址。
- 角色动作/表情对齐：19 个形象包统一具备 22 组动作（新增 `LookAround/Sway/Stretch/Shy/Curious`）与 12 个表情（共享 `_expressions` 模板补齐 `得意/疑惑/嫌弃/兴奋/委屈`），构建/真机全量回归通过。
- GitHub 开源文档体系：中英 README、对外文案库（`docs/APP_INTRO_COPY.md`）、插件社区发布手册（`docs/distribution/PLUGIN_COMMUNITIES.md`）、文档索引、贡献/行为准则/安全策略、Issue 与 PR 模板。

### Changed
- 活动 hook 根解析修复（2026-12-26）：`scripts/hooks/pet_activity_hook.py` 在无 `SIQQIS_ACTIVITY_ROOT` 环境时回落读取本仓 `launcher.env` 的 `SIQQIS_ACTIVITY_ROOT`（与桌宠壳同一份接线），再回退仓根；修复「宿主 hook 写旧根 / 桌宠读产品根」导致小宠无活动证据不显示的问题；`docs/ai/HOOK_INSTALL_CONTRACT.md` 补活动根解析说明。
- 模型配置面板 + 本机 Key 输入（2026-12-25）：新增左栏「模型」入口与面板（API Key 密码框不回显 / 模型名 / Base URL / Provider / 保存 / 清除），走本机写闸门 `GET/POST /api/pet/model-config`，写产品数据文件 `<SIQQIS_CORE_HOME>/engine/data/model_config.json`（不进 git / 不进发行包 / 原子写 0600）；新增 `apps/pet/embodiment/model_config.js`、`test/model_config.test.js`、契约 `docs/ui/MODEL_CONFIG_CONTRACT.md`；`verify` 增面板/接线/路由顺序静态门。
- 状态探针失败缓存（2026-12-25）：`apps/pet/status/process_probe.js` 将失败/超时（`null`）结果同样纳入 TTL 缓存——`tasklist` 慢或超时时，一个 TTL 内不再重复同步阻塞主进程，到期再重试；新增 `test/process_probe_cache.test.js`，`pet_status_route.check.mjs` 恢复 PASS（重读 0ms）。
- UI 布局门隔离（2026-12-25）：`test/ui_layout.check.mjs` 启动 Electron 时加临时 `--user-data-dir`，避免宿主默认 userData 的 localStorage（如「隐宠」开关）跨运行污染 A4/A5 断言；`npm run verify:release` 全绿。
- 品牌中立化 + 接入本仓化（2026-12-25）：全仓文案/注释/测试/文档去违禁词；上游路径统一 `/api/siqqis/*`；环境变量统一 `SIQQIS_*`（`SIQQIS_CORE_HOME/URL/PORT/AUTOSTART/PYTHON`、`SIQQIS_ACTIVITY_ROOT`、`SIQQIS_PET_PORT`）；`launcher.env` 改指 `F:\siqqis` core，supervisor 路径 `home/engine/scripts/ops/siqqis_core_supervisor.py`；桥默认 URL 8899；新增品牌扫描器 `scripts/scan_purity.mjs`（`npm run purity`，含正负对照与全仓零命中回归门）。
- 形象面板精简：选择卡片高度减半（78→40px，缩略图 56→28px）；移除底部「AI 生成/开工坊」入口与「配饰」区（配饰归皮肤，工坊已独立一级 tab）。
- 皮肤 UI：左侧栏拆为「形象 / 主题 / 声音」三个一级 tab（锁定独立）；形象面板高度上限放开到 `calc(100vh - 72px)`（实测 418→688px@760）、形象选项卡行高约 42→78px、缩略图 30→56px。
- 形象列表排序：DS(deepfash) → 国产(Kimi/Qoder/Qwen/Zcode) → 国外(Claude/Gemini/GPT/Mistral/Xai)，组内字母序。
- 小宠行底距统一 `var(--platform-bottom)=84px`（原基础 48px / maid 主题 132px），与大宠视觉底部基线对齐（实测脚底 598→647px）。

### Added
- 左栏锁定按钮升级为双按钮条（`锁定` + `隐宠/显宠`）：小宠可一键隐藏并跨重启保留；隐藏（含面板缩到 80% 以下）期间小宠平台事件提示转投大宠右上角通知栈（按平台 key 合并、同事件去重、保留最多 3 条与限流）。
- AI 新形象工坊部署门控：能力未就绪只显示部署引导 + 一键复制指南针提示词（指向 docs/ai/TOOLCHAIN_CONTRACT.md，由 AI 工具评估安装）；就绪后按模式显示生成入口，打开面板期间 3s/聚焦自动重检。
- 工坊本机配置覆盖 `config/workshop.local.json`（gitignore）：与 `config/workshop.json` / env 合并，出厂态保持可移植；`workshop_capabilities.js` 与 `tools/workshop/toolchain.py` 同口径支持。
- `docs/ui/AI_WORKSHOP_CONTRACT.md` 产品与交互契约。

### Changed
- 深海女仆工坊皮肤：去掉左侧栏图片纹样叠加（角饰/垂饰伪元素与背景图），保留细金边 + 深海底色。

### Fixed
- 多屏缩放修复（2026-12-26）：缩放上限/夹紧改为按窗口当前所在显示器 workArea，几何抽为 `apps/pet/embodiment/panel_bounds.js` + `test/panel_bounds.test.js`；`Ctrl+滚轮` 原地中心缩放不跳屏；`docs/ui/PANEL_SCALE_LOCK_CONTRACT.md §5.3`。
- 发布包排除开发期备份文件（`*.bak*`），并加包内容自检防回潮；`doctor` 对 Electron 45 懒安装二进制改报 WARN。
- 状态源行为门 `test/status_source.check.mjs` 与分状态 TTL 对齐（默认 90s；`working` 600s），并补短回执态过期断言。
- 清理已迁出社交链路留下的死测试 `test/e2e_dom.mjs` / `test/support/local_nostr_relay.mjs` 与 `nostr-tools` 依赖；`ws` 移入 devDependencies。
- `verify` 不再把不入库的模型产物列为必需件（干净克隆可 PASS）；新增状态行为断言门。
- `doctor` 不再因未同步模型资产报 FAIL（改为 WARN，引导页形态）；移除已迁出社交链路的 UDP/中继探针与注册表条目。
- 文档口径对齐：T0 分状态 TTL、hook 已验证宿主（Qoder/DSH；Cursor 明确拒绝）、去掉本机绝对路径表述。

## [0.1.0] - 2026-12-15

### Added
- 静息功耗契约：单 rAF ticker / 30fps 上限 / 2500ms 静息全停（0 帧、0 挂起 rAF、CSS 动画暂停）/ 主画布 `maxPixelRatio=1.5`。
- 状态轮询探针异步化：`tasklist` TTL 缓存 + 后台刷新，消除每 5s 主进程同步阻塞约 0.7s。
- 官方 Logo 与全套图标：新蓝发女仆主图、256 PNG、32 托盘 PNG、多尺寸 ICO、可复现生成脚本；启动器重建与桌面快捷方式刷新。
- 启动器更名为 `硅炁桌宠.exe`（`build.cmd` 薄壳调用 PowerShell 构建脚本，正确处理中文输出名）。

### Changed
- 状态源分状态保鲜：默认 90s，`working` 600s；T0/T2 证据分级保持「永不假报 working」。
- 形象选择跨重启保留；阶段状态播报修复。

### Fixed
- 开箱门补「真有画面」断言（抓 1px 画布假亮）。
- 发布资产瘦身（487MB → 23.4MiB）+ 干净开箱门。
