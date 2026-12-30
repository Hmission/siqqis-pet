# 单发行包契约（0.6.1）· 一个包即全部服务

> 状态：0.6.1 实施基线 · 2026-12-27（P0 防壁默认档位/配置隔离/Eggshell 挂载/Detector 巡检）
> 适用：`F:\SiqqisPet`（对外唯一发行仓 / 唯一发行形态：桌宠前端 + 内嵌硅炁核心）
> 关联：[install.md](../../install.md) · [CORE_RUNTIME.md](CORE_RUNTIME.md) · [../BRAND_NEUTRALITY_CONTRACT.md](../BRAND_NEUTRALITY_CONTRACT.md) · [../ui/MODEL_CONFIG_CONTRACT.md](../ui/MODEL_CONFIG_CONTRACT.md)

## 1. 定调（铁律）

- **一个仓 = 一个包 = 全部服务**：本仓同时包含桌宠壳与硅炁核心引擎，不再单独区分外部 core 目录；安装完成后不依赖任何其它源码路径。
- **数据根在包内、但永不入 git / 永不入发行包**：运行数据统一落 `engine/data/`（SQLite 单库、runtime、model_config.json、日志），`.gitignore` 与打包器双重排除。
- **不携带 API Key**：发行包不含任何密钥；模型 Key 由用户在桌宠左栏「对话 → 模型设置」填写，存本机 `engine/data/model_config.json`（0600，不回显、不入包）。
- **诚实边界**：未实现的能力（跨项目记忆检索、知识图谱、连仓脉动自动巡逻、桌宠项目面板）在本文档与 install.md 如实标注为下一波，不写进安装承诺。

## 2. 仓内构成（顶层）

| 路径 | 角色 | 随发行包 | 随 git |
|---|---|---|---|
| `apps/pet/` | 桌宠壳（Electron 主进程 / 渲染端 / 状态投影 / 具身桥 / 对话内嵌模型设置 / 交互式防壁·知识（记忆/图谱/总览）面板） | ✅ | ✅ |
| `engine/` | 硅炁核心：`siqqis_core`（core 8899，47 路由）、`scripts/`（supervisor、预检、验收、治理、连仓脉动、记忆 CLI、知识图谱构建、防壁控制面/瓮城/语义/伪装）、`config/`、`requirements.txt` | ✅（代码与种子；运行数据除外） | ✅（`engine/data` 运行数据忽略） |
| `engine/.qoder/` | 宿主门禁包：`agents/`（30 专工定义）、`hooks/`（门禁守卫 + 批量/runner）、`rules/`（核心规则 10 件）、`skills/`（69 技能卡）、`settings.json`（守卫接线模板，与 `engine/config/hook_settings_manifest.json` 同源） | ✅ | ✅ |
| `AGENTS.md`、`engine/AGENTS.md` | 宿主契约（Tier1 骨架：gate→route→执行→return、心智三步、红线、收尾）+ 引擎工作区指针 | ✅ | ✅ |
| `ui/`、`social/`、`adapters/` | 身体窗口 UI、共振客户端库、宿主适配器 | ✅ | ✅ |
| `config/`（根） | 桌宠出厂配置（平台表 / 状态契约 / 工坊 / 形象导入） | ✅ | ✅ |
| `tools/`、`vendor/`、`providers/`、`plugins/` | 工坊、启动器源码与二进制、Mochi2D 运行时、Provider 注册表、插件市场包 | ✅ | ✅ |
| `scripts/` | 桌宠脚本 + 核心运维脚本（`payload_scope.py`、`release_check.py`、`verify_engine.py`、`siqqis_release_preflight.py`、`siqqis_release_acceptance.py` 等） | ✅ | ✅ |
| `tests/` | 核心契约与单测（89 项） | ✅ | ✅ |
| `docs/` | 桌宠 + 核心设计/契约文档 | ✅ | ✅ |
| `install.py`、`launch.py`、`scan_purity.py` | 核心安装/身体窗口启动/品牌中立扫描 | ✅ | ✅ |
| `install.md`、`README.md`、`NOTICE`、`LICENSE`、`engine/LICENSE` | 用户安装引导与许可（壳 MIT + 引擎 BUSL-1.1） | ✅ | ✅ |
| `package.json`、`siqqis.plugin.json`、`.version`、`quickstart.json`、`launcher.env` | 版本与接线（三处版本号 + CHANGELOG 同行一致） | ✅ | ✅ |
| `engine/data/` | 数据根：`siqqis_core.db`、`runtime/`、`model_config.json`、`logs/` | ❌（仅 tracked 种子入包） | ❌（运行数据忽略；种子 tracked） |

## 3. 路径解析默认值（单一真源，不写死本机路径）

| 项 | 默认（未设 env 时） | 覆盖 env | 实现 |
|---|---|---|---|
| 核心根 `SIQQIS_CORE_HOME` | 本仓根（`apps/pet/embodiment/core_lifecycle.js::REPO_ROOT`） | `SIQQIS_CORE_HOME` | `core_lifecycle.js` |
| 活动/数据根 `SIQQIS_ACTIVITY_ROOT` | `<本仓根>/engine`（hook 写 `<root>/data/runtime/`，桌宠壳读同一处） | `SIQQIS_ACTIVITY_ROOT` | `main.js` / `pet_activity_hook.py` / `install_hook.py` |
| 核心地址 `SIQQIS_CORE_URL` | `http://127.0.0.1:8899` | `SIQQIS_CORE_URL` / `SIQQIS_CORE_PORT` | `embodiment_bridge.js` / `core_lifecycle.js` |
| 模型配置 | `<本仓根>/engine/data/model_config.json` | `SIQQIS_MODEL_CONFIG_FILE` / `SIQQIS_MODEL_*` | `model_config.js` / `siqqis_core/model_config.py` |
| 监督器 | `<本仓根>/engine/scripts/ops/siqqis_core_supervisor.py` | `SIQQIS_CORE_AUTOSTART=off` 可关闭 | `core_lifecycle.js` |
| 核心数据根 | `<本仓根>/engine/data`（`siqqis_core.db` 等） | `SIQQIS_CORE_STORE_DB` | `siqqis_core_supervisor.py` |

`launcher.env` 出厂态不含任何本机绝对路径（仅注释示例）；桌宠 exe / `start_pet.cmd` / `restart_pet.ps1` 读它，未写即走默认。

## 4. 装到哪里

- **推荐位置：`D:\siqqis`**（盘根下的独立系统目录；Windows 主平台）。
- 不要放：系统盘用户目录、任意项目仓内部、路径含空格或中文的深层目录（`cmd.exe` / 启动器的兼容性考虑）。
- 空间：代码约 50 MB 级；`node_modules`（Electron）与默认形象包另需数百 MB；`engine/data` 随运行增长（SQLite 库 + 日志），建议预留 ≥ 2 GB。
- 多个项目共用**同一个系统目录**；各项目通过「连仓」登记（§7），不复制第二份系统。

## 5. 怎么装（单发行包主路径，Windows）

前置：Node.js ≥ 20；Python ≥ 3.10（`python` 在 PATH）。首次安装执行：

```powershell
# 1) 取得发行包（GitHub release tar.gz 或 git clone），解压/克隆到 D:\siqqis
#    例：git clone https://github.com/Hmission/siqqis-pet.git D:\siqqis
D:
cd D:\siqqis

# 2) 桌宠壳依赖（Electron 等）
npm install

# 3) 核心 Python 依赖
python -m pip install -r engine/requirements.txt

# 4) 启动（任选其一；双击 硅炁桌宠.exe 无黑窗）
npm start
```

启动后发生的事（自动，无需手工配置）：

1. 桌宠主进程检查 `http://127.0.0.1:8899/healthz`；未起则拉起本仓 `engine/scripts/ops/siqqis_core_supervisor.py`（单实例锁 + 崩溃自动拉起）→ core `siqqis-core` 剖面监听 127.0.0.1:8899。
2. 桌宠窗口打开，左栏「模型」「邮件/待办/对话/防壁/成长/项目/记忆/知识」等入口按本仓 core 的数据诚实显示；防壁面板可布防、项目可登记/移除、记忆可编辑/软删、知识可看节点详情。
3. 退出桌宠时收尾自己拉起的 core（外部已存在的 core 不抢占、不杀害）。

### 5.1 填模型 Key（必须，否则对话/后台分类诚实返回 503）

1. 桌宠左栏点「模型」→ 填 API Key、模型名、接口地址（Base URL）、Provider → 保存。
2. 保存在本机 `engine/data/model_config.json`（0600，gitignore，不进包，不回显）；留空 Key 表示保持已保存值；「清除配置」恢复未配置态。
3. 解析顺序：环境变量显式覆盖（`SIQQIS_MODEL_*`）→ 本机 `model_config.json` → API 配置中心卡片（开发/母仓态兼容，普通安装无此文件）。
4. 本机模型（Ollama / vLLM）可不填 Key。字段契约见 [MODEL_CONFIG_CONTRACT.md](../ui/MODEL_CONFIG_CONTRACT.md)。

### 5.2 接 IDE 活动（小宠随 IDE 工作亮起）

```powershell
python scripts/hooks/install_hook.py --host qoder --json
# 或 DSH：
python scripts/hooks/install_hook.py --host dsh --settings <path\to\hooks.json> --json
```

- Qoder 用户级设置可加 `--settings C:\Users\<你>\.qoder-cn\settings.json`（覆盖所有工作区）；
- 加 `--guards` 同时注册引擎门禁守卫（`engine/.qoder/settings.json` 的 17 条接线，写绝对路径；仅支持 `qoder`，`dsh` 会明确拒绝不猜格式）；
- 写后自带真跑一条测试事件并回读 `<repo>/engine/data/runtime/pet_activity.json`，`test.ok=true` 才算 verified；
- 宿主支持与三态验收见 [HOOK_INSTALL_CONTRACT.md](../ai/HOOK_INSTALL_CONTRACT.md)。

### 5.3 可选：宿主插件 / 身体窗口路径

- `python install.py --host generic --target <dir>`：把 payload 复制到宿主扩展/自定义目录（升级保留 `engine/data`），回执 `.siqqis-install.json`；安装后自动生成引导文件（`START_HERE.md` / `ONBOARDING_PROMPTS.md` / `ONBOARDING_PROFILE.template.json` / `init_session.{ps1,sh}`）、投影根 `.qoder` 并生成 MCP 配置；目标含 `.git` 时自动装 `.githooks`；
- `python scripts/siqqis_ops.py verify|repair|reset-state|smoke-test`：新机自检 / 安全修复 / 运行态重置 / 最小烟测（契约 [OPERATIONS_CLI_CONTRACT](../ai/OPERATIONS_CLI_CONTRACT.md)）；
- `python launch.py`：可选 legacy 身体窗口路径（`8888`，非桌宠必需；桌宠为唯一界面）。安装边界与历史矩阵见 [INSTALL_MATRIX.md](INSTALL_MATRIX.md)。

## 6. 如何验证（三态分开报，缺一档即没装完）

| 态 | 命令 | 通过判据 |
|---|---|---|
| **installed** | `node --version`、`python --version`、`npm install`、`python -m pip install -r engine/requirements.txt`、`npm run doctor` | Node ≥ 20 / Python ≥ 3.10；`doctor` 无 FAIL（缺形象资产为 WARN）；目录含 `apps/` `engine/` `ui/` |
| **loaded** | `npm run verify`；`python scripts/verify_engine.py`；`npm run verify:core`（= `verify_engine` + `python -m unittest discover -s tests -q` + `python scan_purity.py --include-engine`）；`npm run purity` | `[verify] RESULT PASS`；`engine ok`；unittest 全绿；品牌中立扫描 0 命中 |
| **verified** | `npm test`；`npm start`（或 `硅炁桌宠.exe`）；`curl http://127.0.0.1:8899/healthz`；`npm run e2e:clean-boot`（可选） | `node:test` 全绿；窗口出现可交互；`/healthz` 200 且 `profile=siqqis-core`、`routes=47`；小宠按 hook 证据亮灭 |

> 说明：`siqqis_release_preflight.py`（7 项）/ `siqqis_release_acceptance.py`（8 项）是发行前自检与实机验收门（要求 core 在线与调度状态落盘），维护者发版前跑；普通安装按上表三态即可。

## 7. 如何连仓（母子连仓）

- **母仓** = 本机安装的硅炁系统（本目录，自动登记为 `role=mother`，含 `siqqis-core-8899` 端点）。
- **肢体** = 你已有的其它项目仓（任意 git 仓库或普通目录；只登记身份与只读 git 元数据，**不改动肢体仓内容**）。
- 唯一真源：`engine/config/repo_registry.json`（`schema: siqqis_core.repo_registry.v3`）。

```powershell
# 登记一个项目为肢体（默认 id 取目录名，kind=agent_light, tier=light）
python engine/scripts/governance/repo_link.py add --path D:\work\my-project --id my-project

# 查看 / 校验 / 解除
python engine/scripts/governance/repo_link.py list
python engine/scripts/governance/repo_link.py check
python engine/scripts/governance/repo_link.py remove --id my-project
```

登记后得到：项目身份（id / 路径 / kind / tier / lifecycle）+ 只读 git 证据（head / branch / commits / 探测时刻，供审计）；`check` 失败即报（重复 id、路径不存在、母仓缺失等）。肢体仓如需主动汇报状态，可自行导出 `SIQQIS_SUBSTATUS.json`（参考脚本 `engine/scripts/governance/export_siqqis_core_substatus.py`，复制进肢体仓运行；不强制）。

**连仓脉动巡逻 + 桌宠「项目」面板（W3-a，已落地；0.6.1 全生命周期）**：`core_scheduler` 每周期跑 `repo_pulse.py --json`（只读探测注册表仓 git 元数据 → `engine/data/runtime/repo_pulse.json`）；core `GET /api/siqqis/subrepos`、`POST /api/siqqis/subrepos/{pulse,register,remove}`；桌宠左栏「项目」面板经 `/api/pet/projects` 读视图、写闸门 `/api/pet/projects/{pulse,add,remove}` 完成脉动/表单登记/两次确认移除（登记后自动脉动）。契约：[EMBODIMENT_PROJECTS_CONTRACT.md](../ui/EMBODIMENT_PROJECTS_CONTRACT.md)。

**跨项目记忆（W3-b，已落地；0.6.1 全生命周期）**：独立 SQLite `engine/data/agent_memory/memories.db`（用户/项目记忆）；`GET /api/siqqis/memory`、`POST /api/siqqis/memory/{add,ingest,update,delete}`；宿主记忆目录只读导入（PATROL-33 due 6h）；`/api/llm/*` 按关键词自动注入相关记忆（`memory_used`）；桌宠左栏「记忆」面板支持搜索/新增/编辑/两次确认软删/导入 + `memory_cli.py`。契约：[EMBODIMENT_MEMORY_CONTRACT.md](../ui/EMBODIMENT_MEMORY_CONTRACT.md)。

**知识图谱（W3-c，已落地；0.6.1 节点详情）**：`build_product_kg.py`（docs/repos/code/memory → `engine/data/{knowledge_graph.json,kg_lite.json,kg_skeleton.json,doc_index.json,kg_slices/}`，Wenpu 查询层兼容）；`GET /api/siqqis/kg/{summary,search,node}` + `POST /api/siqqis/kg/rebuild`；`kg_preflight.py` 产品自包含；`kg_confidence.py` 置信画像；桌宠左栏「知识」面板（合并记忆/图谱，三 tab 总览/记忆/知识图谱）+ `GET /api/pet/kg` + `GET /api/pet/kg/node`（详情+入出边+邻居跳转）+ `POST /api/pet/kg/rebuild` + `GET /api/pet/knowledge/overview`。契约：[EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md](../ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md) · [EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md](../ui/EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md)。

**攻性防壁（0.6.1 交互控制面 + P0/P1 真实化，已落地）**：左栏「防壁」→「攻性防壁」详情卡，拆分为「边界盾 · Eggshell」与「攻性 7 武器」：出厂攻性 7 项全关（合规锁），边界盾默认影子 ON（`eggshell.yaml` 六形态，真实挂载于单包 core）并配安全头 enforce；图谱 7 攻性节点 + 五态明细（configured/implemented/mounted/running/observed）+ 档位步进 拆除/部署/升档/恢复出厂默认 + 核级 master_off/清除 signal + 单武器开关 + 运行自检 6 项 + 最近审计 + 二次确认条。配置隔离：种子 `engine/config/firewall/arsenal.yaml` 只读，运行期覆盖 `engine/data/firewall/arsenal.runtime.yaml`；`core_scheduler` 每周期跑 `detector.py --scan --json` 写 `latest_verdict.json`/`attack_log.jsonl`；`firewall/mount.py` 挂载 Eggshell ASGI 中间件（`SIQQIS_EGGSHELL=off` 可关、`EGGSHELL_CSRF_SECRET` 0600 自动生成）、始终挂载的 `/api/honey/{free-login,admin/probe,bait}`（关闭 404、开启触陷审计）、语义守卫（仅诱饵响应）与伪装层（动态伪装头 + 假漏洞诱饵页落 `banner_served`），三者 config/`master_off.signal`/`SIQQIS_HONEY_TRAPS=off`/`teardown` 热切换无需重启；`stranger_attempts` 增 `by_type`/`recent_events` 明细；`immune_learner` 未挂载（运行确认诚实 6/7）。core 47 路由；`GET /api/siqqis/firewall/situation`、`/api/siqqis/firewall/control/{status,confirm,apply}`（Bearer + 120s 一次性 confirm token；令牌 env 优先否则本机 0600 文件按需生成）；桌宠 `GET /api/pet/home-guard` + `POST /api/pet/firewall/control`（写闸门）。契约：[EMBODIMENT_HOME_GUARD_CONTRACT.md](../ui/EMBODIMENT_HOME_GUARD_CONTRACT.md)。

**诚实边界**：三支柱 + 攻性防壁交互控制面均已落地为本机自包含能力；防壁侧真实挂载为边界盾 Eggshell + 探测器巡检 + 瓮城/语义守卫/伪装层，攻性 7 项中仅 `immune_learner` 未挂载（离线建议生成器，运行确认诚实 0；`deploy_full` 后攻性运行确认 6/7）；本机 core 只监听 127.0.0.1，未接 nginx/frpc 时外沿保持 UNKNOWN，不宣称公网防护；面板盘点与保留只读/CLI 边界见 [PET_INTERACTION_AUDIT.md](../ui/PET_INTERACTION_AUDIT.md)；不做跨机同步、向量语义检索、AST 函数级调用图；`F:\siqqis` 旧独立核心仓已删除（bundle 备份保留）。后续演进见 `docs/ui/EMBODIMENT_CAPABILITIES_ROADMAP.md`。

## 8. 升级 / 回滚 / 卸载

- **升级**：用新发行包覆盖代码文件（`git pull` 或解压覆盖），**保留** `engine/data/`、`apps/pet/public/petpacks/<你的包>`、`config/*.local.json`；再 `npm install`（依赖变化时）→ 重跑 §6 三态；重启桌宠使新代码生效。版本一致性见 `.version` / `siqqis.plugin.json` / `package.json` / `CHANGELOG`。
- **回滚**：升级前备份 `engine/data/`（至少 `siqqis_core.db` 与 `model_config.json`）与旧包目录；回滚 = 恢复旧代码 + 旧 `engine/data/`，重跑 §6。
- **卸载**：退出桌宠 → 删除安装目录（如 `D:\siqqis`）。`engine/data/` 含运行数据与模型 Key，随目录一并删除；若曾用 `install_hook.py` 注册宿主 hook，按 [HOOK_INSTALL_CONTRACT.md](../ai/HOOK_INSTALL_CONTRACT.md) 从宿主设置移除对应条目。

## 9. 安全与隐私

- 发行包不含任何密钥：打包器断言 `model_config.json` / `.env*`（除 `.example`）/ `*.db` / `.bak` 不得入包；`.gitignore` 排除 `engine/data/` 运行数据。
- 核心只监听 `127.0.0.1:8899`；桌宠本机 API 只监听回环，写操作校验同源 + JSON + 进程一次性令牌（`x-pet-token`）。
- 攻性防壁控制走双闸：Bearer 管理员令牌（`SIQQIS_FIREWALL_ADMIN_TOKEN` 优先；否则 `engine/data/runtime/firewall_admin_token` 0600 按需生成）+ 120 秒一次性 `confirm_token`（动作绑定、用后即焚）+ 桌面二次确认条；种子 `engine/config/firewall/arsenal.yaml` 只读，运行期覆盖与 `eggshell_csrf_secret`、`firewall/` 数据（`attack_log.jsonl` / `honey_trap_catches.jsonl` / `adversary_profiles`）均落 `engine/data/`（随运行数据忽略不入包）；攻性 7 项出厂全关，边界盾默认影子；`/api/honey/*` 关闭时返回 404，开启时触陷统一入审计，`SIQQIS_HONEY_TRAPS=off`/`master_off.signal` 优先熄灯。
- 活动 hook 只写白名单字段，stdin 摘要写日志前脱敏（Bearer / `sk-` 等）。
- `repo_link.py` 只读写注册表与 git 元数据（只读），不读肢体仓文件内容、不执行肢体仓脚本。

## 10. 验收与证据（2026-12-26 实测）

> 证据目录：上游运维备份 `backups/siqqis_sync_20261225/evidence/` 下 `single_release_0.5.0_*`（历史基线）与 `single_release_0.6.1_{live,preflight,acceptance,p0_runtime_live}.json`（本轮实测）。

| 项 | 结果 | 说明 |
|---|---|---|
| 核心单测/契约 | ✅ `python -m unittest discover -s tests -q` → **129 OK**（2026-12-28 轻量 ReAct 工作台 + 审计 P0/P1/P2 整改后；含会话/ReAct/审批单源/超时取消/缓存用量/事件/manifest 双向/starmap 回退） | 含 `test_core_profile`（47 路由）、`test_llm_router`、`test_product_invariants`、`test_install`、`test_repo_link`、`test_firewall_control`（configured vs runtime、deploy/deploy_full/teardown/reset_defaults）、`test_firewall_runtime`（8 项：P0 种子只读+运行期覆盖、Eggshell 真挂载与门控、detector 调度 + P1 瓮城/语义/伪装挂载、关闭 404、热切换、统一审计、重启持久化）、`test_knowledge_overview`（3 项：生命周期总览聚合/缺源诚实/置信告警）、`test_core_digest`、`test_repo_pulse`（register/remove）、`test_core_memory`（update/delete）、`test_chat_tools`（工具白名单/确认/审计/缺源诚实/意图）、`test_llm_router`（P0 快照/P1 工具循环/P2 确认流）、`test_chat_session_store`（8 项：会话库 CRUD/分页/锁/审批/待办/事件与全局用量/全文检索/校验）、`test_chat_react`（12 项：会话持久/持久审批/推理工具链/只读权限/压缩待办收口/自动压缩/会话锁恢复/ask 会话/总超时/断流中断/停止接口/缓存与全局用量）、`test_organ_manifest`（6 项：schema/路由唯一/器官登记/工作台登记/core_routes 双向/starmap 回退）、`test_chat_tools`（10 项：白名单/确认/审计/会话搜索交接/记忆/意图） |
| 桌宠单测 | ✅ `npm test` → **82 pass / 0 fail**（0.6.1 实测） | 桥契约覆盖防壁控制（env/本地 token/双闸/失败）、register/remove、memoryUpdate/Delete、getKgNode、getKnowledgeOverview、关闭态零请求；`core_lifecycle` 覆盖默认本仓根与降级 |
| 交互真机门 | ✅ `npm run test:home-guard`（24 PASS）· `npm run test:panels`（16 PASS）· `npm run test:growth`（10 PASS）· `npm run test:chat`（39 PASS） | 防壁边界盾分组/六形态/五态/自检/审计/恢复出厂/图谱节点开关/部署→升档切换 + P1 敲门来源分布/最近敲门明细/最近敲门审计/外沿未观测提示；项目/记忆/知识全生命周期；成长 5 卡可视 + 口径展开 + 刷新；对话工具动作行/工具徽章/确认条（确认/取消/风险）+ 工作台会话侧栏折叠/切换/⋯菜单（重命名/置顶/归档恢复/软删与彻底删除）/新对话/右抽屉折叠/待办概览活动/整理上下文/停止/模式权限/分页加载/交接导出/记忆候选保存 + 未配置模型引导条 + CTA + 中文错误；写闸门 403（2026-12-28 实测） |
| 静态/结构门 | ✅ `npm run verify` RESULT PASS；`verify_engine` engine ok；`scan_purity.py --include-engine` 与 `scan_purity.mjs` 0 命中 | 含单发行包接线门（`launcher.env` 无本机绝对路径、hook/main 活动根 = `<repo>/engine`） |
| UI 布局门 | ✅ `node test/ui_layout.check.mjs` 全部通过 | 隔离 `--user-data-dir`；B5 记忆/B5b 项目/B5c 知识/B5d 防壁（改名与开合） |
| 打包自检（0.5.0 历史基线） | ✅ `package/siqqis-pet-0.5.0.tar.gz`（2313 文件 / 75.2 MiB，默认形象包）与 `siqqis-pet-0.5.0-no-assets.tar.gz`（61.5 MiB） | 0.5.0 打包实测留档；0.6.1 结构改动不触碰打包器，发布前可按 `npm run package` 重打新版本包 |
| 干净解包探针（0.5.0 历史基线） | ✅ 解包到临时目录：`verify_engine` rc0、unittest OK、purity 0 命中；隔离端口 18899 supervisor 拉起 core → `/healthz` 200 `routes=18`；全量必含件齐（含 `engine/LICENSE`） | 0.5.0 打包实测留档，不依赖 git 元数据或外部 core 路径 |
| 单仓实机 E2E（0.5.0 历史基线） | ✅ 停旧 `F:\siqqis` core/桌宠 → 数据迁至 `F:\SiqqisPet\engine\data` → 仅从本仓启动桌宠（无任何 `SIQQIS_*` env）：electron(3992) → supervisor(7084, `F:\SiqqisPet\engine\scripts\ops\...`) → core(16920, cwd `F:\SiqqisPet\engine`) 8899 | 0.5.0 实测留档：`/healthz` 200 `profile=siqqis-core routes=18`；`/api/pet/embodiment` `connected`；`/api/pet/status` `activity=working`；调度 `invariants pass 8/0`、RSI 五相位 rc 全 0 |
| 发行前门 | ✅ preflight **7/7 PASS**；acceptance **8/8 PASS** | acceptance 首跑 `pet_connected` 因刚启动 warm-up 超 1.5s 记 fail，重跑 8/8，端点实测 0.08–0.13s（已如实记录） |
| 发布门 | ✅ `python scripts/release_check.py` **7/7 PASS**（version / tests / worktree / payload-scope / purity / payload-audit / release） | `release.py` 暂存改走 `payload_scope.iter_payload`（与 `install.py` 同一清单），不再夹带 `launcher.env` 等根文件 |
| P0 实机写闸门验证 | ✅ `single_release_0.6.1_p0_runtime_live.json`：经桌宠 `POST /api/pet/firewall/control` 实测 `deploy` → 攻性 4/7 `std`（运行期覆盖生成、seed sha 不变、边界影子）→ `deploy_full` → 7/7 `high` → `reset_defaults` → 0/7 `off`（覆盖删除、边界影子恢复、seed 不变） | 6 项自检全绿；Pet 读面与 core 一致 |
| P1 实机无害环回探针 | ✅ `single_release_0.6.1_p1_runtime_live.json`：关闭时 `/api/honey/free-login` 与 `/.env` 均 404；`deploy_full` 后攻性配置 7/7、运行确认 6/7（仅 immune_learner 未挂载）；`/api/honey/free-login` 200 假 token+弹头标头、`/api/honey/admin/probe` 200、`/.env` 200 假 env+伪装头；`stranger_attempts` 3 次（banner 1 + honey 2）且 `by_type`/`recent_events` 有值；`reset_defaults` 回出厂（边界影子 ON/攻性 0/7），探针记录已清理还原 | core 47 路由；6 项自检全绿；seed 未改 |
| 对话全量系统能力（2026-12-27） | ✅ `npm run test:core` **103 OK** · `npm run test:chat` **21 PASS** · live `/api/pet/chat/stream` 实测「防壁状态/待办/系统状态」返回实时工具结果，确认流「运行治理检查 → 确认」执行并写 `engine/data/chat/actions.jsonl` 审计 | P0 系统快照 / P1 只读工具（14）/ P2 确认动作（12）；不新增路由仍 38；缺源诚实；无任意 shell/文件读写/网络工具 |
| 轻量 ReAct 工作台 + 审计整改（2026-12-28） | ✅ `npm run test:core` **129 OK** · `npm test` **82 pass** · `npm run test:chat` **39 PASS** · `python scripts/audit_release.py` PASS · `python engine/scripts/governance/starmap_query.py summary` PASS | 会话 SQLite `chat.db` v2（移除 goal/plan、新增 events/全局用量/cache）+ 9 条会话/审批/停止路由（core 47）+ `chat_approval_service` 审批单源 + ReAct 8 轮/6 工具/总超时/取消/停止 + 模式权限选择与事件审计 + 分页/交接导出/记忆候选确认/彻底删除 + 左右栏折叠/会话「⋯」菜单/全量会话搜索；拆 `chat_session_tools.py`/`chat_sessions.js`；无 DSH 兼容/新运行时/文件终端工具 |
| 侧边栏治理 + 生命周期总览 | ✅ 核心 129 OK · `test:panels` 16 PASS · `test:chat` 39 PASS · `test:ui` PASS · `test:home-guard` 24 PASS；live `/api/siqqis/knowledge/overview` 返回真实数据（memories 108 / KG 403 nodes 884 edges / citable / 9D not_integrated），桌宠 `/api/pet/knowledge/overview` connected；live HTML 左栏 `rail-knowledge` / `工坊` 就位、旧 `rail-model`/`rail-memory` 消失 | 路由 47；证据见 `single_release_0.6.1_sidebar_live.json` |
