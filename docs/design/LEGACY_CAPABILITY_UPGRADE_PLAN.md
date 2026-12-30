# 旧版全量发行包 → 硅炁单发行包 · 能力升级计划（0.6.2 基线）

> 状态：active · 2026-12-30 · 基线版本 0.6.2
> 来源：对旧版全量发行包（2026-09 期 v0.9.x 系列）与 `F:\SiqqisPet` 的文档 / 文件 / 路由 / 启动入口逐项对账，并按 2026-12-30 用户口径修正迭代。
> 用途：固定「该升级什么 / 不该升级什么 / 怎么验收」，后续每个版本勾销。

## 1. 口径修正（2026-12-30 定调）

- **唯一用户界面 = 硅炁桌宠**（Electron 壳 + 左栏面板 + 对话工作台）。
- **8888 端口不是桌宠必需**：旧版 Admin 2D 控制台 / 天体仪全页（8888）与身体窗口不再作为升级目标；旧 `admin_ui`（71 文件）不恢复。
- **8099 控制台 Web UI 不恢复**；旧守护进程里仍有价值的周期能力（guardian / survival / self_heal / nightwatch / 全量 PATROL）改为走 `core_scheduler` 或显式 CLI 入口迁入。
- 旧版 `api/**`、`human_review/**`、业务面板与业务 SOP 属业务层 / 历史，不随发行包。
- 一句话：**只补「没有界面的能力与可运维性」，不补旧控制台。**

## 2. 现状基线（0.6.2）

- 运行链：Electron → `engine/scripts/ops/siqqis_core_supervisor.py` → core `siqqis-core` 127.0.0.1:8899；后台由 `core_scheduler` 跑 8 项 + RSI 五相位（每 7200s）。
- 已随包：core 86 路由；`engine/scripts` 707 文件；`engine/.qoder`（30 专工 / 69 技能 / 10 核心规则 / 23 hooks / 17 条守卫接线）；根 `AGENTS.md`；19 个形象包经 GitHub Release `v0.6.2` 资产分发。
- 已确认对齐（非遗漏）：核心 API（归一化后旧路由全覆盖，另有 25 条新增）、services/auth/database/models/events/contracts/observability、数据种子 59 文件、thinking_framework、capability_exports、repo_link / 记忆 / KG / 防壁 / ReAct 工作台。

## 3. 待升级清单

### P0 — 新机部署后立刻能感知

| ID | 项 | 旧包基线 | 当前状态（0.6.2） | 目标落点 | 验收 |
|---|---|---|---|---|---|
| U-01 | 安装引导体验 | `init/guided-init` 生成 START_HERE / ONBOARDING_PROMPTS / init_session | `siqqis_core_experience_init.py` / `workspace_init.py` 在包内但 **0 调用方**；`install.py` 只做复制 + `verify_engine` | `install.py` 接入体验层并在安装输出指向 START_HERE / ONBOARDING | 新目录执行 `install.py --host generic --target X` 后存在 START_HERE.md 等；单测覆盖 |
| U-02 | 自检 / 修复 / 重置态 / 烟测 CLI | `verify` / `repair` / `reset-state` / `smoke-test` | 缺（仅维护侧 `verify_engine.py` / `release_check.py`，非用户入口） | 产品 CLI：`verify` / `repair` / `reset-state` / `smoke-test`；修复只重放缺失、不删用户数据 | 干净机 verify 全绿；损坏文件 repair 可修复；reset-state 仅清运行态 |
| U-03 | 后台周期能力接线 | 29 个 PATROL + guardian 24 文件 + survival 11 + self_heal 6 + nightwatch 5 | 文件全在，但默认链只跑 `core_scheduler` 8 项 + RSI 5；guardian / survival / self_heal / nightwatch 无入口 | 关键周期项接 `core_scheduler`（due 频率 / 状态落盘 / 单项失败不杀进程）或提供显式 CLI；状态见 `engine/data/runtime/siqqis_core_scheduler_state.json` | 单周期干跑产出逐项 rc；状态文件含 executed / skipped；单测 |
| U-04 | 宿主接线入口 | `.cursor`(230) + `.qoder` + `.githooks` + `.mcp.json` | 仅 `engine/.qoder`（137 文件）；无 `.githooks` / `install_git_hooks.py`；无宿主 `mcp.json`；无 commands | 根 `.qoder` 薄接线（或安装器投影到宿主）；补 `.githooks` + `install_git_hooks.py`；由 `engine/config/mcp_ssot.json` 生成宿主 MCP 配置；补 5 commands | Qoder 打开仓库根可见 agents/skills/rules；git hooks 可一键安装；MCP 配置可生成 |
| U-05 | 运行向 SOP 精选 | 197 份 SOP 中约 15 份运行向 + QUICK_START / TROUBLESHOOTING | `docs/` 无 `sop` / `platform` / `troubleshooting` / `quickstart` | 回迁精选 SOP（启动 / 升级 / 备份恢复 / 自愈 / 防壁 / 守护 / 孵化 / 回家 / 星图 / 思考 / MCP / 浏览器租约 / 上下文注入）+ README_QUICK_START + TROUBLESHOOTING（品牌中立） | docs/INDEX 可检索；相对链接 0 断链 |

### P1 — 能力补齐与口径清理

| ID | 项 | 现状（0.6.2） | 目标 |
|---|---|---|---|
| U-06 | 缺失脚本 / 服务 | 缺 `mcp_servers/kg_wenpu_server.py`（旧 16 → 新 15）、`search/kg_wenpu/rag_service.py`、`search/kg_wenpu/rag_index_refresh.py`、`governance/chain_verify.py`；`scripts/config/mcp_ssot_sync.py` 被 `mcp_ssot.json` / `mcp_version_audit.py` 引用但两包均缺 | 补回并纳入回归；`kg_chain_sentinel` 引用不再断 |
| U-07 | 规则 / 专工 / 技能缺口 | `.cursor/rules` 112 → `engine/.qoder/rules` 10；旧 `.cursor/agents` 20 中缺 4（`code-router-navigator` / 旧版 reader / `git-governor` / `self-check-runner`）；commands 0 | 精选规则回迁（治理 / daemon / 浏览器 / 代码卫生等）；评估 4 个旧专工是否入注册表；补 commands 5 件 |
| U-08 | legacy 8888 / 8099 口径清理 | `engine/run-siqqis_core-admin.bat`、`engine/run.bat` 菜单、`serve.py` full profile、`adapters/*.md`、`docs/design/CORE_RUNTIME.md`、`docs/design/CAPABILITY_MATRIX.md` 仍描述 8888 / 8099 / 生命服务 | 统一标注 deprecated / 可选实验；文档口径对齐「桌宠不需要 8888」；`launch.py` 身体窗口标可选实验或退场 |
| U-09 | `.cursor` 兼容面 | 仅 `engine/.qoder`；文档宣称支持 Qoder / Cursor / DSH，但无对应投影面 | 若保留 Cursor / DSH 支持：安装器按需投影；否则收窄宿主支持声明 |

### P2 — 可选 / 按需，不做默认承诺

| ID | 项 | 处理 |
|---|---|---|
| U-10 | 旧 3D / 天体仪前端与 `admin_ui` | 明确不恢复；由桌宠面板（态势 / 成长 / 防壁 / 项目 / 记忆 / 知识）替代 |
| U-11 | 旧业务 SOP / 业务面板（计费 / 课程 / 剪辑 / Review 台） | 不随包 |
| U-12 | `kg_wenpu` 在线 RAG 服务 | 如需要在线检索再启；当前产品 KG 走 `build_product_kg` + 本地查询 |

## 4. 版本落点与波次

- **0.6.3**：U-01 + U-02 + U-04 —— 新机「安装 → 引导 → 自检 → 宿主接线」闭环。
- **0.6.4**：U-03 + U-05 + U-06 + U-07 —— 后台周期能力、SOP、缺件与规则。
- **0.6.5**：U-08 + U-09 —— legacy 口径清理与宿主面收口。
- 每波验收：`python scripts/release_check.py --json`（7/7）、`python -m unittest discover -s tests -q`、`python scan_purity.py --include-engine`、`node scripts/scan_purity.mjs`。

## 5. 不做 / 已对齐 checklist

- [x] 核心 API 路由对齐（旧包 61 → 新包 86，归一化后旧路由全覆盖）
- [x] `engine/scripts`、数据种子 59 文件、thinking_framework、capability_exports 已随包
- [x] 30 专工 / 69 技能 / 10 规则 / 23 hooks / 17 条守卫接线（`engine/.qoder`）
- [x] 19 个形象包经 GitHub Release `v0.6.2` 资产分发（不塞 git 树）
- [x] 旧 `admin_ui` / 8888 / 8099 / `human_review` 判为不做项（非遗漏）
- [ ] U-01 … U-09 待做（按第 4 节波次）

## 6. 复跑对账命令（只读）

```bash
cd F:/SiqqisPet
# 1) 确认 8888/8099 只在 legacy 文档/脚本出现
grep -rn "8888\|8099" README.md install.md docs/design/CORE_RUNTIME.md docs/design/CAPABILITY_MATRIX.md engine/run*.bat adapters/ 2>/dev/null
# 2) 确认 admin_ui 不恢复（预期 0）
git ls-files | grep -c admin_ui
# 3) 核对包内脚本 / 文档计数
ls engine/scripts | wc -l
find docs -type f | wc -l
# 4) 现有门禁
python scripts/release_check.py --json
python -m unittest discover -s tests -q
python scan_purity.py --include-engine
node scripts/scan_purity.mjs
```
