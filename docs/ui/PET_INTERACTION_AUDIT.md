# 桌宠前端交互与全生命周期盘点（PET_INTERACTION_AUDIT）

> 状态：0.6.1 实施基线 · 2026-12-27（P0/P1 防壁 + 侧边栏治理：对话合并模型 / 知识合并记忆与图谱 + 生命周期总览）
> 触发：大王指出「家门→防壁 / 详情卡→攻性防壁」，并要求盘点「哪些能力被裁剪成不可交互的死功能，正常应可交互、可管理全生命周期」。
> 范围：`apps/pet/public/index.html` 全部左栏入口/面板/托盘入口 × `apps/pet/main.js` 本机路由 × `embodiment_bridge.js` × 内嵌 core 控制面。
> 用户面文案审计（去开发术语）见 [PET_UI_MICROCOPY_AUDIT.md](PET_UI_MICROCOPY_AUDIT.md)。

## 0. 判定原则

- **读面也要可交互**：纯观测投影（成长、状态胶囊、小宠事件卡）没有写对象，但可以用结构化卡片 + 可视化 + 刷新 + 口径展开来交互，不做死文字。
- **有实体的能力必须可管**：项目（登记表）、记忆（条目）、知识图谱节点（派生图产物）、攻性防壁（武器/档位/核级开关）都必须能从桌宠完成「看 → 查 → 建/改/删/处置」闭环，而不是只留摘要逼用户回 CLI。
- **安全写入三件套**：同源 + JSON + `x-pet-token` 写闸门；破坏性动作两次点击/二次确认；执行链写审计与不改项目仓文件。
- **保留边界要写明**：确实不适合桌面直做的（如待办 apply 真实执行、彻底删除记忆），在面板/契约里写清去向，不算死功能。

## 1. 本轮修复（0.6.1）

| 能力 | 修复前（不合理裁剪） | 修复后（全生命周期） |
|---|---|---|
| **攻性防壁**（原名「家门防壁」） | 只有「结论 / 敲门记录 / 应急与边界」三块只读摘要；`control` 字段显示了却无入口；看不到 `arsenal` 武器/档位，无法部署或开关 | 左栏更名 **防壁**，详情卡更名 **攻性防壁**；P0 起拆分为「边界盾 · Eggshell」与「攻性 7 武器」：边界盾默认影子开 + 六形态 + 开关；SVG 布防图谱（中心 `已部署 x/y` + 三瓣 + 7 攻性节点，点击开关）+ 五态明细（部署/实现/挂载/运行/观测）；档位步进（拆除 `teardown` / 部署 `deploy` / 升档 `deploy_full` / 恢复出厂 `reset_defaults`）；核级开关（`master_off` / `clear_master_signal`）；运行自检 6 项 + 最近审计日志；每次动作走二次确认条 → `POST /api/pet/firewall/control` → core `confirm→apply` 双闸（Bearer + 120s 一次性 confirm token）→ 刷新态势；控制不可用/缺 arsenal 诚实降级 |
| **项目 · 连仓** | 只读列表 + 刷新脉动；登记/移除必须手工跑 `repo_link.py`，面板成半死功能 | 新增登记表单（路径/id/显示名/kind/tier，Enter 可提交）；登记成功自动脉动；每行肢体「移除」两次点击确认（5 秒复位，母仓不可移除）；错误码与中文信息原样展示；CLI 保留给脚本化 |
| **记忆 · 跨项目** | 能搜/导入/新增，但改不了、删不掉；写错只能去翻 SQLite/CLI | 每条记忆「编辑」预填表单（标题/内容/范围/项目/类型/标签）→「更新记忆」→ `POST /api/pet/memory/update`；「删除」两次点击确认 → `POST /api/pet/memory/delete`（默认软删）；编辑取消/关闭清态；CLI 保留 |
| **知识图谱** | 只能搜和重建；节点列表是静态 div，看不到入/出边与相邻节点 | 结果行可点 → `GET /api/pet/kg/node?id=` 展示节点元信息 + 出边/入边（关系 + 邻居类型 + 标签 + 总数）；邻居可继续点击跳转；「关闭详情」/Esc 收起；重建成功自动收起旧详情；节点不存在/失败诚实显示原因 |

同时修复：记忆列表渲染时因 `memoryBusy` 恒为真导致「编辑/删除」按钮永久置灰（改为仅当前编辑项禁用，命中由 handler 防重入）。

## 2. 全量交互矩阵（0.6.1 盘点）

| 入口/面板 | 读 | 管理/写 | 判定 | 后端真源 / 边界 |
|---|---|---|---|---|
| **防壁 · 攻性防壁** | 态势 / 边界盾六形态 / 攻性 7 武器五态 / 探测器 / 敲门记录（来源分布 + 最近敲门明细）/ 应急与外沿 / 自检 6 项 / 最近审计（含最近敲门审计） | 单武器开关、档位 拆除/部署/升档、恢复出厂默认、master_off、清除 signal | ✅ 全生命周期 + 真实挂载/巡检/热切换（P0+P1） | `/api/pet/home-guard`、`POST /api/pet/firewall/control` → `/api/siqqis/firewall/{situation,control/{status,confirm,apply}}`；令牌 env 优先，否则本机 0600 文件自动生成；种子只读 + 运行期 `arsenal.runtime.yaml` 覆盖；瓮城/语义/伪装真实挂载且关闭 404；只走 `arsenal_toggle` 审计路径 |
| **项目 · 连仓** | 母仓/肢体身份、head/分支/脏数、脉动新鲜度 | 刷新脉动、表单登记、两次点击移除 | ✅ 全生命周期（本轮补齐） | `/api/pet/projects/{,pulse,add,remove}` → `/api/siqqis/subrepos/{,pulse,register,remove}`；只写注册表 + 只读 git 元数据，不动肢体仓文件 |
| **知识 · 记忆与图谱**（原独立记忆/知识合并） | 总览（记忆池/图谱/生命周期/9D/治理健康）+ 记忆检索/统计 + 图谱规模/命中/节点详情 | 记忆新增/编辑/软删/导入；图谱重建；总览只读刷新 | ✅ 合并面板 + 生命周期总览（彻底删除留 CLI；自动轮转不做） | `/api/pet/knowledge/overview`、`/api/pet/memory/*`、`/api/pet/kg/*` → `/api/siqqis/knowledge/overview`、`/api/siqqis/memory/*`、`/api/siqqis/kg/*`；两库不混写；9D 未接入诚实标注 |
| **待办（演化待决策）** | pending 列表 + 摘要/建议 | 接受 / 拒绝（两段式确认） | ✅ 审批生命周期完整；`--apply` 保留 CLI | `/api/pet/todos`、`POST /api/pet/todos/decide` → core `evolution/{pending,accept,reject}`；`accept` 只记录审批不执行；真实执行需 `evolution_lineage.py --apply`（1 人审批铁律后人工触发，避免桌面误执行） |
| **邮件（收件箱）** | inbox/archived、SSE 新信、详情 | 已读、恢复、批量已读（写闸门）；**core_scheduler 每周期投递「核心周期摘要」**（按日 dedup） | ✅ 收件箱语义完整且已有生产者（0.6.1 修）；无「发信/删除」 | `/api/pet/inbox*` → core `outbox*`；单发行包无旧 daemon，改由 core_scheduler 产摘要；空态如实提示；归档可恢复 |
| **对话（含模型设置）** | 历史会话（工作台多会话/分页/模式权限/交接导出/记忆候选/审批取消）+ 模型状态/配置表单（Key 不回显） | 流式发送、停止、重命名/置顶/归档恢复/彻底删除、待办/概览/活动/交接；模型设置内联保存/清除（未配置自动展开并禁用输入/发送） | ✅ 模型入口合并入对话（完整交互；测试连接 = 可选增强） | `/api/pet/chat/{stream,sessions*,approvals/*/decide}` + `/api/pet/model-config` → `engine/data/chat/chat.db` + `engine/data/model_config.json`（0600）；未配置调用诚实返回 503/SSE error |
| **成长** | 5 卡：通道 / 技能树进度环 / 思维条形图 / 上下文增益 / 演化 | 刷新（重新拉取）+ 每卡「查看口径/收起口径」展开明细 | ✅ 结构化 + 可视化 + 交互（0.6.1 重做） | `/api/pet/growth` → core observation growth 通道；缺测/缺百分比不伪造；无写操作（证据由 hook/core 调度产生） |
| **形象 / 主题 / 声音** | 当前形象包/主题/静音与音量 | 切换形象/皮肤、切主题、提示音/界面音开关 + **音量滑杆 + 试听** | ✅ 交互完整（0.6.1 修默认音量=0 的静音 bug） | 本地配置 + `pet_sfx.js`（8 槽、默认音量 0.35、`preview()` 试听）；删除/离线导入形象走 `scripts/petpack_import.py` |
| **工坊**（原 AI 工坊） | 工具链/能力检测/任务状态 | 按引导生成/导入新形象（能力门控） | ✅ 1.0 既有交互保留 | 工坊本地配置 + 外部工具链按需授权；左栏与形象相邻 |
| **锁定 / 隐宠** | 锁定/隐宠状态 | 一键锁定（位置/尺寸/穿透）、隐宠显隐 | ✅ 完整；解锁走托盘右键（防误点，契约写明） | 本机窗口状态；`panel_bounds.js` / 托盘 |
| **状态胶囊 / 小宠事件卡** | 治理分/失败数/心跳；平台小宠事件证据 | —（观测面） | ○ 只读合理 | 状态投影 + 本地 hook；无写对象 |
| **托盘菜单** | 面板快捷入口/面板缩放/锁定/退出 | 打开各面板、重置缩放、显隐控制 | ✅ 与左栏同一组 open* 入口（防壁已更名同步） | `main.js` Tray |

## 2.1 P0 补强（2026-12-27）：从「可交互配置面」到「真实边界 + 可自检」

| 项 | 实现/证据 |
|---|---|
| 默认档位澄清 | 攻性 7 项出厂全 OFF（合规锁）；边界盾 Eggshell 独立分组、默认影子 ON（记录不拦截）+ 安全头 enforce；面板顶部显示攻性档位与运行确认，不把边界盾计成攻性部署 |
| 配置隔离 | 种子 `engine/config/firewall/arsenal.yaml` 只读（实测 deploy/deploy_full/reset 后 sha 不变）；运行期覆盖 `engine/data/firewall/arsenal.runtime.yaml`；`reset_defaults` 删除覆盖并清 signal |
| Eggshell 真挂载 | `firewall/mount.py` 在 core ASGI 挂载六形态中间件（`SIQQIS_EGGSHELL=off` 直通、`EGGSHELL_CSRF_SECRET` 0600 自动生成）；`csrf_guard.exempt_paths` 放行 `/api/`、`/healthz` |
| Detector 巡检 | `core_scheduler` 每周期 `detector.py --scan --json` 写 `latest_verdict.json` + `attack_log.jsonl`，调度状态记 `firewall_detector`；新鲜度阈值 `SIQQIS_FIREWALL_DETECTOR_MAX_AGE_S` |
| 五态与自检 | 每武器 `configured/implemented/mounted/running/observed/data_quality/freshness`；控制台「运行自检 6 项」+ 最近 10 条审计；图谱下五态明细展开 |
| 实机验证 | 经桌宠写闸门 `deploy` → 攻性 4/7 std → `deploy_full` → 7/7 high → `reset_defaults` → 0/7 off；seed 未改、覆盖文件按动作生成/删除；证据 `backups/siqqis_sync_20261225/evidence/single_release_0.6.1_p0_runtime_live.json` |

## 2.2 P1 补强（2026-12-27）：攻性武器真实挂载 + 敲门审计 + 诚实外沿

| 项 | 实现/证据 |
|---|---|
| 瓮城 Honeytrap | `/api/honey/{free-login,admin/probe,bait}` 始终挂载（路由契约 34→37）；关闭时端点返回 404 且零审计；开启时假响应并写 `honey_trap_catches.jsonl` + 统一 `attack_log.jsonl (honey_triggered)` |
| 语义守卫 SemanticGuard | `PromptBombFooterMiddleware` 仅对 `/api/honey/*`（且 semantic_guard ∧ honeytrap 开）加 `X-SIQQIS_CORE-PromptBomb-Probe`；端点仅在该开关下嵌入 `HONEY_TRAP_2026_04` 弹药，不污染正常业务响应 |
| 伪装层 Deception | 新增 `siqqis_core/firewall/deception.py`（不依赖缺失的 human_review 包）：动态伪装头（`X-Powered-By` / `X-Request-Id`）与假漏洞诱饵页（`/.env`/`/.git/config`/`/wp-login.php` 等），命中写 `banner_served` 审计 |
| 热切换 | 三武器均按 `is_enabled` 每请求判定：`teardown` / `master_off.signal` / `SIQQIS_HONEY_TRAPS=off` 立即生效，无需重启；`SIQQIS_EGGSHELL=off` 只熄边界盾 |
| 敲门审计 | `stranger_attempts` 合并统计 `banner_served` + `honey_triggered`（排除 synthetic），新增 `by_type` / `recent_events` / `latest_event_ts`；bridge 白名单透传；面板敲门记录显示来源分布与最近明细，控制台审计区显示最近敲门审计 |
| 自检与外沿诚实 | `runtime_mount` 自检要求 7 个核心挂载面齐备（缺项明示）；面板写入「仅服务本机环回 127.0.0.1；外沿（nginx/frpc）未观测，不宣称公网防护」；`immune_learner` 未挂载 → `deploy_full` 后运行确认 6/7 |
| 实机验证 | `single_release_0.6.1_p1_runtime_live.json`：关闭时 honey/decoy 404；`deploy_full` 后探针 200（假 token/弹头/假 env/伪装头）；`stranger_attempts` 3 次（banner 1 + honey 2）；`reset_defaults` 回出厂；探针记录清理还原 |

## 2.3 侧边栏治理（2026-12-27）：对话+模型、知识+记忆、工坊命名、分组排序

| 项 | 实现/证据 |
|---|---|
| 对话内嵌模型 | 移除 `#rail-model` / `#model-panel`；对话头部 `#model-state-chip` + `#chat-model-toggle`，设置区 `#chat-model-settings` 内嵌；未配置自动展开 + 提示条 + 输入/发送禁用，保存后折叠恢复，清除后重新展开禁用；`/api/pet/model-config` 与 `model_config.json` 不变 |
| 知识合并面板 | 移除 `#rail-memory` / `#rail-kg` / `#memory-panel` / `#kg-panel` 独立入口；`#rail-knowledge` → `#knowledge-panel`，三 tab「总览 / 记忆 / 知识图谱」；记忆 CRUD/导入与图谱检索/重建/节点详情能力零丢失；两库仍分离（`memories.db` vs 派生 KG） |
| 轻量 ReAct 工作台（2026-12-28） | 会话 SQLite `chat.db`（sessions/messages/runs/steps/approvals/todos/checkpoints）+ `chat_react.py`/`chat_context.py`/`chat_session_router.py`；多会话侧栏（新建/搜索/切换/重命名/置顶/归档恢复/软删与彻底删除）、顶栏模式/权限、消息分页、停止、右抽屉（待办/概览含缓存事件/活动记录/交接导出 + 记忆候选确认）；ReAct 8 轮/6 工具、reasoning/usage（含 cache）、`chat_approval_service` 审批单源、总超时/取消/停止/会话锁；保持旧 chat/LLM 接口与写闸门；不搬 DSH、不新增运行时/文件终端工具 |
| 对话全量系统能力（2026-12-27） | 单包 `chat_tools.py` + `llm_router.py`：P0 只读系统快照每轮注入；P1 只读工具（系统/治理/防壁/项目/知识记忆/记忆检索/图谱检索/待办/邮件/演化/成长/天眼/服务/能力清单）；P2 受控动作（防壁控制/项目登记移除脉动/记忆增改删导入/图谱重建/收件箱已读/演化审批/治理体检）先二次确认、确认后执行并写 `engine/data/chat/actions.jsonl` 审计；确定性意图兜底 + 模型原生 tools 循环（≤4 轮，`SIQQIS_CHAT_NATIVE_TOOLS=0` 可关）；无任意 shell/文件/网络工具；缺源标未知 |
| 生命周期总览（P0-B） | 新增 core `GET /api/siqqis/knowledge/overview`（路由 37→38）+ 桌宠 `GET /api/pet/knowledge/overview` + 桥 `getKnowledgeOverview`；总览展示记忆池（scope 环图/类型条/软删/宿主导入新鲜度/轮转）、知识图谱（类型/关系条/置信口径/构建新鲜度）、生命周期流（宿主导入→记忆库→图谱→9D）、治理健康告警；缺源/9D 未接入诚实显示不补 0 |
| 命名与排序 | 「AI 工坊」→「工坊」（与形象相邻，内部 id/路由不变）；左栏四组：日常（待办/邮件/对话）· 守护（防壁/成长）· 本地资产（项目/知识）· 外观与创作（形象/工坊/主题/声音）+ 底部锁定/隐宠；扁平 13→11 个功能入口 |
| 诚实边界 | 不做自动记忆轮转/清理（rotation 仅软删除）；9D 未随单包接入（`not_integrated`）；总览只读、不改数据 |
| 测试与门 | `test:panels` 16 PASS（总览 + 记忆 + 图谱合一面板）；`test:chat` 39 PASS（内嵌模型展开/禁用/面板内展开 + 工具动作行/工具徽章/确认条/取消/风险 + 工作台会话/右抽屉/整理上下文/停止/模式权限/分页/交接导出/记忆候选/彻底删除）；`test:ui` PASS（顺序/命名/tab）；core 129 OK、node 82；`verify` / `lint_frontend` / `verify:core` 通过 |

## 3. 保留的合理边界（不是死功能）

1. **待办 apply**：接受只记录审批；`--apply` 会标记谱系已执行，需要明确执行记录与评估，保留 CLI 人工触发（契约已有说明与两段式确认）。
2. **记忆彻底删除/恢复**：桌面只做软删，避免不可逆误删；`memory_cli.py delete --hard` 或 DB 运维处理。
3. **邮件发信/删除**：产品收件箱只承载系统消息，不提供对外发信；归档+恢复覆盖「清出视野」需求。
4. **成长只读**：证据投影，不接受手写；写入口在 IDE hook 与 core 调度。
5. **形象包删除/离线导入**：走 `petpack_import.py`/文件管理并单独确认，避免工坊/桌面误删用户资产。
6. **知识图谱手工编节点**：图谱是 `build_product_kg.py` 的派生索引，生命周期是重建而非逐节点编辑；详情/关系浏览已补齐。
7. **模型测试连接**：当前保存即生效且调用失败诚实报错；如后续需要可作为独立小波增强（非本波必做）。

## 4. 验收门（本轮实跑）

| 门 | 命令 | 结果 |
|---|---|---|
| 核心单测（含防壁 + 生命周期总览 + 对话工具链 + ReAct 工作台） | `npm run test:core`（`python -m unittest discover -s tests -q`） | **129 OK**（含 `tests/test_firewall_control.py`、`tests/test_firewall_runtime.py` 8 项、`tests/test_knowledge_overview.py` 3 项（聚合/缺源/置信告警）、`tests/test_core_digest.py`、`test_repo_pulse.py`、`test_core_memory.py`、`test_chat_*`、`test_organ_manifest.py`、47 路由契约） |
| 桥与前端单测 | `npm test` | **82 pass / 0 fail**（getHomeGuard、controlFirewall、register/remove、memoryUpdate/Delete、getKgNode、getKnowledgeOverview、关闭态零请求） |
| 攻性防壁真机门 | `npm run test:home-guard` | **24 PASS**：改名、四块齐（无结论卡）+ 头部态势芯片、边界盾分组/六形态/五态明细 8 行、自检 6/6 + 审计、控制不可用禁用、quiet 7 攻性节点图谱、点节点→确认条→confirm→apply（Bearer + 一次性 token）→刷新节点、档位取消零请求、teardown→刷新、**部署→「部署」4/7 std→升档→「升档」7/7 high→恢复出厂→0/7 off 边界影子开**、P1 来源分布/最近敲门明细/最近敲门审计/外沿未观测提示、视觉可读性、不可达/关闭零请求 |
| 面板生命周期真机门 | `npm run test:panels` | **16 PASS**：写闸门 403；项目登记/脉动/错误/两次点击移除；知识总览（记忆池/图谱/生命周期/9D/治理）；切记忆 tab 编辑/更新/两次点击删除；切图谱 tab 节点详情/邻居/关闭；合并面板关闭 |
| 成长真机门 | `npm run test:growth` | **10 PASS**：5 卡结构（通道/技能树/思维框架/上下文增益/演化）+ 进度环/条形图/统计块 + 口径展开/收起 + 刷新触发新请求 + warming 诚实 + 不可达/关闭零请求 |
| 对话真机门 | `npm run test:chat` | **39 PASS**：写闸门 403/参数校验/流式发送/Markdown/续聊/失败诚实 + 工具动作行/工具徽章/确认条（确认/取消/风险）+ 工作台会话侧栏折叠/切换/⋯菜单（重命名/置顶/归档恢复/软删与彻底删除）/新对话/右抽屉折叠/整理上下文/停止/模式权限/分页/交接导出/记忆候选保存 + 未配置模型中文错误 + 对话内「模型设置」自动展开/输入发送禁用 + 「去配置模型」面板内展开 + 关闭零请求 |
| 前端静态门 | `node scripts/lint_frontend.mjs` | PASS（DOM 162 / CSS 59 / JS $() 148，无死样式/死 $()/未加载脚本） |
| 布局与静态接线 | `npm run test:ui` / `npm run verify` | B5d 防壁改名与开合通过；verify 含新路由顺序与 needle；详见本轮最终验证记录 |
| 品牌中立 | `npm run purity` / `python scan_purity.py --include-engine` | 0 命中 |
