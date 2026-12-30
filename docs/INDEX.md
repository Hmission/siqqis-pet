# Siqqis Pet 文档索引（docs/INDEX）

> 新人 / AI 从这里进：先读仓库根 [README](../README.md) 与 [install.md](../install.md)。

## 对外入口与契约

| 文档 | 用途 |
|---|---|
| [README](../README.md) | 软件介绍 / 功能 / 宿主支持 / 快速开始 / 底层设计 |
| [install.md](../install.md) | 安装与连仓唯一事实源（装到哪 D:\siqqis / 怎么装 / 模型 Key / 三态验收 / 连仓 / 升级回滚卸载） |
| [design/SINGLE_RELEASE_PACKAGE](design/SINGLE_RELEASE_PACKAGE.md) | 单发行包契约（桌宠 + 内嵌硅炁核心：目录地图 / 路径默认值 / 连仓 / 边界） |
| [design/LEGACY_CAPABILITY_UPGRADE_PLAN](design/LEGACY_CAPABILITY_UPGRADE_PLAN.md) | 旧版全量包 → 单发行包能力升级计划（0.6.2 基线：待补 / 不做 / 波次 / 验收；8888 非桌宠必需） |
| [APP_INTRO_COPY](APP_INTRO_COPY.md) | 对外文案库（短 / 标准 / 极简 / 各插件社区字段） |
| [distribution/PLUGIN_COMMUNITIES](distribution/PLUGIN_COMMUNITIES.md) | GitHub 与插件社区发布手册（DSH / Qoder / 千问办公 / WorkBuddy / 豆包） |
| [QUICK_START](QUICK_START.md) | 5 步快速上手 |
| [TROUBLESHOOTING](TROUBLESHOOTING.md) | 排障手册 |
| [sop/README](sop/README.md) | 运行 SOP 索引（启动运维 / 守护自愈 / 备份血缘 / 防壁 / 记忆知识 / 门禁专工 / MCP） |
| [CHANGELOG](../CHANGELOG.md) | 更新日志 |
| [CONTRIBUTING](../CONTRIBUTING.md) / [CODE_OF_CONDUCT](../CODE_OF_CONDUCT.md) / [SECURITY](../SECURITY.md) | 贡献 / 行为准则 / 安全策略 |

## AI 消费侧契约（docs/ai）

| 文档 | 用途 |
|---|---|
| [HOOK_INSTALL_CONTRACT](ai/HOOK_INSTALL_CONTRACT.md) | IDE 接入（hook 注册 + 三态验收 + 宿主支持矩阵） |
| [ASSET_IMPORT_CONTRACT](ai/ASSET_IMPORT_CONTRACT.md) | 成品形象 zip/目录接入（安全校验 + 零残留） |
| [TOOLCHAIN_CONTRACT](ai/TOOLCHAIN_CONTRACT.md) | 形象生成三段服务依赖与部署调用 |
| [OPERATIONS_CLI_CONTRACT](ai/OPERATIONS_CLI_CONTRACT.md) | 运维与宿主接线 CLI 契约（0.6.3：ops verify/repair/reset-state/smoke-test · guided-init · 根 .qoder 投影 · git hooks · MCP 生成） |

## UI / 体验契约（docs/ui）

| 文档 | 用途 |
|---|---|
| [PET_IDLE_POWER_CONTRACT](ui/PET_IDLE_POWER_CONTRACT.md) | 静息功耗契约（单 ticker / 30fps / 静息全停 / maxPixelRatio） |
| [AI_WORKSHOP_CONTRACT](ui/AI_WORKSHOP_CONTRACT.md) | AI 新形象工坊契约（一级 tab / 380px / 能力门控 / 部署提示词） |
| [EMBODIMENT_INBOX_CONTRACT](ui/EMBODIMENT_INBOX_CONTRACT.md) | 具身桥 · 收件箱/邮件契约（W0 桥 + W1 收件箱 V1：端点 / 三态 / 交互 / 门 / 回滚） |
| [EMBODIMENT_SITUATION_CONTRACT](ui/EMBODIMENT_SITUATION_CONTRACT.md) | 具身桥 · 体征/治理态势契约（W2：skyeye+vitals 只读快照 / 态势面板 / 三态 / 门） |
| [EMBODIMENT_CAPABILITIES_ROADMAP](ui/EMBODIMENT_CAPABILITIES_ROADMAP.md) | 硅炁桌宠 = siqqis 具身 · 能力回归路线图（W0–W10 波次总表 + 交付模板 + 执行清单） |
| [EMBODIMENT_TODOS_CONTRACT](ui/EMBODIMENT_TODOS_CONTRACT.md) | 具身桥 · 待办/审批契约（W3：演化待决策 读取 + 两段式确认接受/拒绝） |
| [EMBODIMENT_MIND_CONTRACT](ui/EMBODIMENT_MIND_CONTRACT.md) | 具身桥 · 记忆/会话契约（W4：今日会话记忆 + 心智态只读面板） |
| [EMBODIMENT_EVOLUTION_CONTRACT](ui/EMBODIMENT_EVOLUTION_CONTRACT.md) | 具身桥 · 治理交互/复盘契约（W5：演化闭环九段 + 统计 + 时间线只读面板） |
| [EMBODIMENT_CHAT_CONTRACT](ui/EMBODIMENT_CHAT_CONTRACT.md) | 具身桥 · 对话/指令契约（W6 + W9 修订：复用原 chat_client.js/chat.css，走 /api/pet/chat/* 写闸门 + 历史代理，compact SSE） |
| [EMBODIMENT_CHAT_SESSION_CONTRACT](ui/EMBODIMENT_CHAT_SESSION_CONTRACT.md) | 具身工作台 · 会话/ReAct/生命周期契约（chat.db 模型、会话 API、持久审批、上下文压缩、工作台 UI、验收） |
| [EMBODIMENT_GROWTH_CONTRACT](ui/EMBODIMENT_GROWTH_CONTRACT.md) | 具身桥 · 成长/共振契约（W7：observation growth 通道只读面板；共振如实标未就绪） |
| [EMBODIMENT_HOME_GUARD_CONTRACT](ui/EMBODIMENT_HOME_GUARD_CONTRACT.md) | 具身桥 · 攻性防壁契约（防壁）：W8 收口 + 0.6.1 交互 + P0 默认档位/配置隔离/Eggshell 挂载/Detector 巡检/五态自检 + P1 瓮城·语义·伪装挂载/热切换/敲门审计/外沿诚实 |
| [EMBODIMENT_PROJECTS_CONTRACT](ui/EMBODIMENT_PROJECTS_CONTRACT.md) | 项目 · 连仓面板契约（W3-a：注册表 + repo_pulse 快照 + `/api/siqqis/subrepos[/pulse|register|remove]` + 左栏「项目」面板「登记/脉动/两次确认移除」） |
| [EMBODIMENT_MEMORY_CONTRACT](ui/EMBODIMENT_MEMORY_CONTRACT.md) | 跨项目记忆契约（W3-b：用户/项目记忆库 + `/api/siqqis/memory*` 含 update/delete + 宿主记忆只读导入 + 对话注入 + 左栏「记忆」面板编辑/软删） |
| [EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT](ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md) | 知识图谱契约（W3-c：docs/repos/code/memory 图谱 + `/api/siqqis/kg/*` + `/api/pet/kg/node` 节点详情/邻居跳转 + Wenpu 查询兼容 + 知识面板「图谱」tab） |
| [EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT](ui/EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md) | 知识与记忆生命周期总览契约（合并面板总览/记忆/图谱三 tab + `/api/siqqis/knowledge/overview` + `/api/pet/knowledge/overview` + 缺源/9D 诚实边界） |
| [PET_UI_MICROCOPY_AUDIT](ui/PET_UI_MICROCOPY_AUDIT.md) | 桌宠前端卡片文案审计（用户面去开发术语：防壁/成长/知识/项目/对话/待办/工坊/小宠卡清理对照） |
| [PET_INTERACTION_AUDIT](ui/PET_INTERACTION_AUDIT.md) | 桌宠前端交互与全生命周期盘点（0.6.1 + P0/P1：防壁/项目/记忆/知识补齐、边界盾/五态/自检/审计/恢复出厂/敲门明细/外沿提示 + 保留只读/CLI边界 + 验证门） |
| [UI_EXPOSURE_AUDIT](ui/UI_EXPOSURE_AUDIT.md) | 前端 UI 暴露面审计（卡片清单 / 该看·不该看分级 / 能力映射矩阵 / 攻性防壁·星图未映射结论） |
| [PANEL_SCALE_LOCK_CONTRACT](ui/PANEL_SCALE_LOCK_CONTRACT.md) | 面板缩放与锁定 |
| [PET_SMALL_PET_SIZE_CONTRACT](ui/PET_SMALL_PET_SIZE_CONTRACT.md) | 小宠显示尺寸（234px） |
| [SMALL_PETS_VISIBILITY_CONTRACT](ui/SMALL_PETS_VISIBILITY_CONTRACT.md) | 左栏锁定/隐宠双按钮条 + 小宠显隐与消息转大宠通知栈 |
| [2026-12-12-pet-ui-unification-plan](ui/2026-12-12-pet-ui-unification-plan.md) | UI 统一改造历史计划（历史记录） |
| [sfx-credits](ui/sfx-credits.md) | 自产 UI 音效说明 |

## 审计与交接记录（历史）

| 文档 | 说明 |
|---|---|
| [audit/2026-12-12-pet-ui-closure-audit](audit/2026-12-12-pet-ui-closure-audit.md) | 2026-12-12 UI 闭环审计（历史快照，部分债已修） |
| [audit/REACT_WORKBENCH_FULL_AUDIT_2026-12-28](audit/REACT_WORKBENCH_FULL_AUDIT_2026-12-28.md) | 轻量 ReAct 工作台全链路复查报告（规划落地判定 + 6D/星图/KG 排查 + P0–P2 整改方案） |
| [handoff/2026-12-28-chat-workbench-window](handoff/2026-12-28-chat-workbench-window.md) | 轻量 ReAct 工作台窗口变更记录与交接（提交链 / 交付 / 验收证据 / 边界回滚 / DSH 0.4.0 观察） |
| [handoff/2026-12-12-launcher-done](handoff/2026-12-12-launcher-done.md) | 启动器落地记录（已更名为 `硅炁桌宠.exe`） |
| [handoff/2026-12-12-launcher-handoff](handoff/2026-12-12-launcher-handoff.md) | 启动器交接记录（历史） |

## 内嵌硅炁核心与发行（design / 运维）

| 文档 | 用途 |
|---|---|
| [design/CORE_RUNTIME](design/CORE_RUNTIME.md) | 核心运行时（siqqis-core 8899 / 47 路由 / 调度 / SQLite 会话库 / 监督器 / 模型解析链） |
| [design/REACT_SELF_MANAGEMENT_PLAN](design/REACT_SELF_MANAGEMENT_PLAN.md) | 轻量 ReAct 自我管理工作台方案（现状盘点 / 迭代升级决策 / 会话与 ReAct 架构 / 波次与验收） |
| [design/SINGLE_RELEASE_PACKAGE](design/SINGLE_RELEASE_PACKAGE.md) | 单发行包契约（0.6.1：本仓即全部服务；安装/验证/连仓/交互面/升级回滚/边界） |
| [BRAND_NEUTRALITY_CONTRACT](BRAND_NEUTRALITY_CONTRACT.md) | 品牌中立契约（三词禁用 + 扫描器口径） |
| [design/LIFE_SERVICE_RUNTIME](design/LIFE_SERVICE_RUNTIME.md) | 运行时说明（0.4.x 期；core 8899 取代 8099 生命服务） |
| [SYNC_BASELINE_0.4.0](SYNC_BASELINE_0.4.0.md) | 0.4.0 双仓同步基线（历史记录） |
| [RELEASE_PLAN](RELEASE_PLAN.md) | 0.2.0 发行方案（历史，已被 0.5.0 单发行包取代） |

## 许可与商标

- [LICENSE](../LICENSE) · [ASSETS_LICENSE](../ASSETS_LICENSE) · [TRADEMARK](../TRADEMARK) · [THIRD_PARTY_NOTICES](../THIRD_PARTY_NOTICES.md)
