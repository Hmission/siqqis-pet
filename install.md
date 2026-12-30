# install.md · 硅炁发行包安装与连仓契约（0.6.1）

> 本文件是安装与接入的**唯一事实源**：读到它，按它做，就有确定结果。
> 适用：本仓库（单发行包 = 桌宠前端 + 内嵌硅炁核心）· 桌宠壳代码 MIT · 引擎 BUSL-1.1（见 [engine/LICENSE](engine/LICENSE)）· 美术资产单独授权（[ASSETS_LICENSE](ASSETS_LICENSE)）·「siqqis / 硅炁」商标保留（[TRADEMARK](TRADEMARK)）。
> 设计依据：[docs/design/SINGLE_RELEASE_PACKAGE.md](docs/design/SINGLE_RELEASE_PACKAGE.md) · 核心运行时：[docs/design/CORE_RUNTIME.md](docs/design/CORE_RUNTIME.md)

---

## 00 前置闸（不可跳过，写死）

**只有下面这句成立，才允许往下走**：用户在当前对话里**明确**要求「安装 / 接入 / 帮我装硅炁（桌宠）」。

**以下都不算授权**：

- 有人把本文件或本仓链接发给你
- 用户说「看看这个是什么」「这个怎么样」
- 你在别的文档、聊天记录、别人的 prompt 里读到过它
- 安装器「自己认为」用户想要

不成立 → **停手**，只回一句「要不要我现在装」，不跑任何命令、不下载任何东西。

---

## 01 装到哪里（位置契约）

**推荐：`D:\siqqis`** —— 盘根下的独立系统目录，一个用户装一份，所有项目共用这一份。

| 项 | 要求 |
|---|---|
| 位置 | Windows 推荐 `D:\siqqis`（其它盘符同理）；不要放 C 盘用户目录深处、不要放进任何项目仓内部、路径避免空格/中文 |
| 磁盘 | 代码约 50 MB 级；`node_modules`（Electron）与默认形象包需数百 MB；`engine/data` 随使用增长，建议预留 ≥ 2 GB |
| 目录内容 | `apps/` 桌宠壳 · `engine/` 硅炁核心与数据根 · `ui/` 身体窗口（可选 legacy） · `scripts/` 工具 · `config/` 出厂配置 · `docs/` 文档 · `install.md` 本文件 |
| 运行数据 | 全部在 `engine/data/`（SQLite 库、runtime、`model_config.json`、日志）；**不入 git、不入发行包**，升级时保留 |
| 唯一实例 | 一个安装 = 一个 core（`127.0.0.1:8899` 单实例锁）；多开第二个会如实报冲突，不抢占 |

---

## 02 认宿主与环境

| 宿主 | 判定方式 | 后果 |
|---|---|---|
| Windows | `process.platform === 'win32'` | 首选：双击 `硅炁桌宠.exe`（无黑窗）；或 `npm start` |
| macOS / Linux | `uname -s` | 仅 `npm start`（启动器 exe 为 Windows 专属，未验证其它平台） |
| 其他 | — | 停手，报「未验证宿主」，不猜 |

三件事必须核过，缺一不装：

1. `node --version` → **≥ 20**
2. `python --version` → **≥ 3.10**（核心引擎与 hook 使用；`python` 需在 PATH）
3. 目标目录可写，且不在 `node_modules/` 内部

版本不够 → 报缺什么，**不要**擅自升级系统运行时。

---

## 03 怎么装（单发行包，幂等）

### 3.1 取得发行包

二选一，落到目标目录（示例 `D:\siqqis`）：

- **GitHub Release tar.gz**：下载最新资产解压到 `D:\siqqis`；
- **git clone**：`git clone https://github.com/Hmission/siqqis-pet.git D:\siqqis`。

### 3.2 安装依赖（在安装目录执行）

```powershell
cd D:\siqqis
npm install                                   # 桌宠壳：Electron 等（devDependency 首次启动自动下载二进制）
python -m pip install -r engine/requirements.txt   # 核心引擎依赖（FastAPI/Uvicorn/httpx/psutil 等）
```

### 3.3 启动

```powershell
npm start                                     # 或 Windows 双击 硅炁桌宠.exe（无黑窗）
```

启动自动完成：

1. 桌宠主进程检查 `http://127.0.0.1:8899/healthz`；未起则拉起本仓 `engine/scripts/ops/siqqis_core_supervisor.py` → core 以 `siqqis-core` 剖面监听 `127.0.0.1:8899`（38 条路由，单实例锁 + 崩溃自动拉起）；
2. 桌宠窗口出现；左栏「邮件 / 待办 / 对话 / 防壁 / 成长 / 项目 / 记忆 / 知识 / 模型 / 形象 / 主题 / 声音」按本仓 core 数据工作；攻性防壁控制/项目登记/记忆编辑删除/知识节点详情都可直接在面板操作；
3. 无需任何环境变量或手工路径配置（`SIQQIS_CORE_HOME` 默认即本仓根）。

**无模型/无显卡可启动**：没同步形象包时显示引导页而不是角色（不白屏、不假造）；没填模型 Key 时对话/后台分类诚实返回未配置（`model_not_configured`），不假装回答。

**获取官方形象包（19 个）**：从本仓 GitHub Release `v0.6.5` 下载 `siqqis-petpacks-0.6.5.tar.gz`，解压到 `apps/pet/public/petpacks/`（含 `index.json`、19 个官方形象包与共享 `_expressions/_motions/_platforms/_skins`）；许可见 [ASSETS_LICENSE](ASSETS_LICENSE)。

### 3.4 填模型 Key（必须，用于对话与系统后台调用）

发行包**不携带任何 API Key**。启动后在桌宠左栏点「模型」：

| 字段 | 说明 |
|---|---|
| API Key | 必填（Ollama / vLLM 本机模型可留空）；保存后不再回显，留空再次保存 = 保持原 Key |
| 模型名 | 例如 `deepseek-v4.1-flash` |
| 接口地址（Base URL） | OpenAI 兼容地址，如 `https://.../v1`（兼容 `/compatible-mode/v1`） |
| Provider | `openai_compatible` / `dashscope` / `deepseek` / `doubao` / `ollama` / `vllm` |

保存即生效（落本机 `engine/data/model_config.json`，0600，不进包）。契约：[docs/ui/MODEL_CONFIG_CONTRACT.md](docs/ui/MODEL_CONFIG_CONTRACT.md)。

### 3.5 接 IDE 活动（让小宠随 IDE 干活亮起）

```powershell
python scripts/hooks/install_hook.py --host qoder --json
# Qoder 用户级（覆盖所有工作区）：加 --settings C:\Users\<你>\.qoder-cn\settings.json
# 同时装引擎门禁守卫（gate/route/return 硬阻断；仅 qoder）：加 --guards
# DeepSeek Harness：--host dsh --settings <hooks.json 路径>
```

- 写入后安装器真跑一条 `SessionStart` 测试事件并回读 `<安装目录>/engine/data/runtime/pet_activity.json`，`test.ok=true` 才算 verified；
- 支持矩阵与三态验收：[docs/ai/HOOK_INSTALL_CONTRACT.md](docs/ai/HOOK_INSTALL_CONTRACT.md)。

### 3.5.1 运维 CLI 与宿主接线（0.6.3）

```powershell
python scripts/siqqis_ops.py verify --json        # 自检（只读）
python scripts/siqqis_ops.py smoke-test --json    # 最小烟测（core 应用导入 + 路由数）
python scripts/siqqis_ops.py repair --json        # 安全修复（只补缺失，不删用户数据）
python scripts/siqqis_ops.py reset-state --dry-run # 先预览；确认后加 --yes（只清运行态）
python scripts/hooks/install_git_hooks.py --json  # 安装 .githooks/pre-commit
```
- 通过 `install.py` 安装时，目标目录根自动生成 `START_HERE.md` / `ONBOARDING_PROMPTS.md` / `ONBOARDING_PROFILE.template.json` / `init_session.{ps1,sh}`、工作区根 `.qoder/`（专工/技能/规则/命令/守卫接线）与 `.mcp.json`；完整契约见 [docs/ai/OPERATIONS_CLI_CONTRACT.md](docs/ai/OPERATIONS_CLI_CONTRACT.md)。

### 3.6 可选能力（各自单独授权）

| 要什么 | 命令 | 契约 |
|---|---|---|
| 装一个成品形象 | `python scripts/petpack_import.py --src <zip\|dir> --json` | [docs/ai/ASSET_IMPORT_CONTRACT.md](docs/ai/ASSET_IMPORT_CONTRACT.md) |
| 从零生成形象 | 见工坊能力图与工具链探测 | [docs/ai/TOOLCHAIN_CONTRACT.md](docs/ai/TOOLCHAIN_CONTRACT.md) |
| 宿主插件扩展目录安装（保留数据升级） | `python install.py --host generic --target <dir>` | [docs/design/INSTALL_MATRIX.md](docs/design/INSTALL_MATRIX.md) |
| 单独起 legacy 身体窗口（8888，可选非必需） | `python launch.py` | [docs/design/CORE_RUNTIME.md](docs/design/CORE_RUNTIME.md) §7 |

---

## 04 验证（三态，必须分开报）

| 态 | 命令 | 通过判据 |
|---|---|---|
| **installed** | `node --version`、`python --version`、`npm install`、`python -m pip install -r engine/requirements.txt`、`npm run doctor` | Node ≥ 20 / Python ≥ 3.10；`doctor` 无 FAIL（缺形象资产是 WARN，非 FAIL）；目录含 `apps/` `engine/` `ui/` |
| **loaded** | `npm run verify`；`python scripts/verify_engine.py`；`npm run verify:core`；`npm run purity` | `[verify] RESULT PASS`；`engine ok`；核心 unittest 全绿；品牌中立扫描 0 命中 |
| **verified** | `npm test`；`npm run test:home-guard`；`npm run test:panels`；`npm start`（或 `硅炁桌宠.exe`）；`curl http://127.0.0.1:8899/healthz` | `node:test` 全绿；攻性防壁/项目/记忆/知识交互真机门 PASS；窗口可交互、小宠按证据亮灭；`/healthz` 返回 `200` 且 `{"profile":"siqqis-core","routes":34}` |

`npm run verify:core` = `python scripts/verify_engine.py && python -m unittest discover -s tests -q && python scan_purity.py --include-engine`。

**已安装 ≠ 已加载 ≠ 已验证。** 只在磁盘上看到文件，只能报 installed。任何一档没过——照实报「哪一档没过」，不许把三档合并成一句「装好了」。

`npm run doctor` 探环境与依赖；`npm run verify` 探仓结构/接线/契约；二者分工不同，都要跑。

---

## 05 如何连仓（把已有项目登记为肢体）

安装目录里的硅炁 = 母仓（登记表里 `role=mother`，含 `siqqis-core-8899` 端点）；你的其它项目仓 = 肢体。真源是 `engine/config/repo_registry.json`。

```powershell
cd D:\siqqis

# 登记一个项目仓（只读 git 元数据，不修改该项目任何文件；默认 id=目录名）
# 也可在桌宠左栏「项目」面板表单登记（登记成功自动脉动）
python engine/scripts/governance/repo_link.py add --path D:\work\my-project --id my-project

# 可选项：--name "显示名" --kind agent_light|agent_independent|resource|artifact --tier light|full|passive

# 查看 / 校验 / 解除
python engine/scripts/governance/repo_link.py list
python engine/scripts/governance/repo_link.py check
python engine/scripts/governance/repo_link.py remove --id my-project
```

- `add` 自动确保母仓条目存在，写入肢体条目（id / 路径 / kind / tier / lifecycle + 只读 git 证据 head/branch/commits/探测时刻）；
- `check` 不通过直接非零退出并列出原因（重复 id、目录不存在、母仓缺失等），不假报成功；
- 多项目共用同一个安装目录：先装好系统（03），再对你关心的项目逐个 `add`；
- 登记后：核心调度每周期做**连仓脉动**（只读探测各仓 git 元数据 → `engine/data/runtime/repo_pulse.json`）；桌宠左栏「项目」面板可看母仓/肢体身份、head/分支/未提交改动与脉动新鲜度，表单可登记新肢体、每行两次点击可移除（母仓不可移除），点「刷新脉动」立即现采（写闸门）；
- 肢体仓可选自行导出 `SIQQIS_SUBSTATUS.json`（参考 `engine/scripts/governance/export_siqqis_core_substatus.py`，复制进肢体仓运行），母仓只读该文件。

**诚实边界**：连仓当前 = 登记 + 身份/证据 + 自动脉动巡逻 + 桌宠「项目」面板 + 宿主级活动 hook；跨项目记忆与知识图谱见 §05.1 / §05.2 与 [docs/design/SINGLE_RELEASE_PACKAGE.md](docs/design/SINGLE_RELEASE_PACKAGE.md) §7。

---

## 05.1 跨项目记忆（用户记忆 / 项目记忆）

- 存储：本机独立 SQLite `engine/data/agent_memory/memories.db`（不进 git、不进包；不改宿主 `MEMORY.md`）。
- 桌宠左栏「记忆」面板：搜索 / 导入宿主记忆（只读读取宿主记忆目录）/ 记一条新记忆（用户或项目，项目填连仓 id）/ 每条可「编辑」（预填表单→更新）与「删除」（两次点击确认，默认软删）；对话（`/api/llm/*`）会按关键词自动参考最多 3 条相关记忆。
- CLI（安装目录执行）：

```powershell
python engine/scripts/agent/memory_cli.py ingest --scope user --json
python engine/scripts/agent/memory_cli.py list --scope project --project my-project --json
python engine/scripts/agent/memory_cli.py add --scope project --project my-project --title "构建约定" --content "用 uv + pytest"
python engine/scripts/agent/memory_cli.py ingest --scope project --project my-project --root D:\work\my-project\docs --json
python engine/scripts/agent/memory_cli.py search pytest --json
```

- 契约见 [docs/ui/EMBODIMENT_MEMORY_CONTRACT.md](docs/ui/EMBODIMENT_MEMORY_CONTRACT.md)。

---

## 05.2 知识图谱（仓/模块/文档/代码/记忆）

- 桌宠左栏「知识」面板：搜索（类型筛选：文档/代码/模块/仓库/记忆）+ 点击节点查看详情（模块/路径 + 出边/入边 + 邻居连续跳转）+「重建图谱」（写闸门，只读扫描本机文件/记忆）。
- CLI（安装目录执行）：

```powershell
python engine/scripts/search/build_product_kg.py --json     # 构建图谱（~0.3s）
python engine/scripts/search/build_product_kg.py --check    # 校验产物与 manifest
python engine/kg_wenpu.py find memory                       # Wenpu 查询（find/hotspots/coupling/modules/stats）
python engine/scripts/search/kg_query.py --node core_scheduler --json
python engine/scripts/search/kg_preflight.py "连仓脉动" --json
```

- 产物落 `engine/data/`（运行数据，不进 git/包）：`knowledge_graph.json`、`kg_lite.json`、`kg_skeleton.json`、`doc_index.json`、`kg_slices/`、`knowledge_graph/manifest.json`；核心调度每周期自动刷新。
- 契约见 [docs/ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md](docs/ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md)。

---

## 05.3 攻性防壁（防壁 · 可部署可交互 · 边界盾真实挂载）

- **默认档位**：出厂攻性 7 项默认全部关闭（合规锁）；边界盾 Eggshell 独立成组、默认开启且为影子模式（只记录不拦截），响应安全头 enforce。
- 桌宠左栏「防壁」→「攻性防壁」详情卡：先「边界盾 · Eggshell」卡（模式/六形态/开关），再 SVG 布防图谱（中心 `已部署 x/y` + 兵器/伪装/技能反制三瓣 + 7 个攻性武器节点，点击开关）+ 可展开五态明细（部署/实现/挂载/运行/观测）；档位步进「拆除 / 部署 / 升档 / 恢复出厂默认」（`teardown` / `deploy` / `deploy_full` / `reset_defaults`）；核级开关「触发 master_off / 清除 signal」；控制台下方运行自检 6 项与最近审计；每次动作需在二次确认条确认。
- **配置隔离**：`<安装目录>/engine/config/firewall/arsenal.yaml` 是只读种子；运行期改动只写 `<安装目录>/engine/data/firewall/arsenal.runtime.yaml`；「恢复出厂默认」删除运行期覆盖并清除 `master_off.signal`。
- **真实挂载与巡检**：Eggshell 中间件真实挂载（六形态；`SIQQIS_EGGSHELL=off` 关闭；CSRF 密钥自动生成 0600 `engine/data/runtime/eggshell_csrf_secret`）；核心调度每周期运行探测器扫描写 `engine/data/firewall/latest_verdict.json` 与 `attack_log.jsonl`。
- **攻性真实挂载（P1）**：`/api/honey/{free-login,admin/probe,bait}` 始终挂载，攻性关闭时返回 404、开启时触陷并写 `honey_trap_catches.jsonl` + `attack_log.jsonl`；语义守卫只对 `/api/honey/*` 诱饵响应注入提示词弹头；伪装层提供动态伪装头与假漏洞诱饵页（命中写 `banner_served`）。`SIQQIS_HONEY_TRAPS=off`、`master_off.signal`、`teardown` 均立即生效，无需重启；`immune_learner` 当前未挂载（运行确认诚实 6/7，不假报）。
- **诚实外沿**：单包 core 只监听环回，未接 nginx/frpc 时外沿状态为 UNKNOWN；面板明示「本机环回 · 外沿未观测」，不宣称公网防护。
- 控制双闸：桌宠写闸门（同源 + JSON + `x-pet-token`）→ core `POST /api/siqqis/firewall/control/confirm` 取 120 秒一次性 `confirm_token` → `POST /api/siqqis/firewall/control/apply`（Bearer 管理员令牌 + 动作绑定 + 用后即焚）。
- 管理员令牌无需手工配置：优先读 env `SIQQIS_FIREWALL_ADMIN_TOKEN`；未设时 core 在 `<安装目录>/engine/data/runtime/firewall_admin_token` 按需生成（0600），`control.token_source` 如实报 `env` / `local_file`。
- 诚实降级：控制不可用/缺 arsenal 配置/上游不可达时面板明示原因，档位禁用且不画合成图；`SIQQIS_HONEY_TRAPS=off` / `SIQQIS_EGGSHELL=off` 优先级高于面板。
- 契约见 [docs/ui/EMBODIMENT_HOME_GUARD_CONTRACT.md](docs/ui/EMBODIMENT_HOME_GUARD_CONTRACT.md)；全量交互盘点见 [docs/ui/PET_INTERACTION_AUDIT.md](docs/ui/PET_INTERACTION_AUDIT.md)。

---

## 06 升级 / 回滚 / 卸载

### 升级

```powershell
# 先备份 engine/data（至少 siqqis_core.db 与 model_config.json）
git pull                    # 或解压新发行包覆盖代码文件（不动 engine/data、你的形象包）
npm install
python -m pip install -r engine/requirements.txt
npm run verify
npm test
```

- 不覆盖用户数据：`engine/data/`、`apps/pet/public/petpacks/<你的包>`、`config/workshop.local.json` 保留；
- `config/` 出厂值与用户改动冲突时**报冲突**，不静默覆盖；
- 升级后重启桌宠并重跑 04 三态，否则等于没升级（旧进程可能还活着）。

### 回滚

恢复旧代码目录 + 升级前备份的 `engine/data/`，重跑 04。

### 卸载

- 退出桌宠 → 删除安装目录（如 `D:\siqqis`）；`engine/data/` 内的运行数据与模型 Key 随目录删除；
- 若装过宿主 hook：按 [docs/ai/HOOK_INSTALL_CONTRACT.md](docs/ai/HOOK_INSTALL_CONTRACT.md) 从宿主设置（如 `settings.json` 的 `hooks` 节点）移除指向本安装目录的条目；
- 先给预览（删什么、留什么、各占多大），用户确认后再动手；删用户形象包需单独确认。

---

## 07 失败处理

| 情况 | 正确反应 |
|---|---|
| `verify` 未过 | 停，报明细；不要「再试一次」糊过去 |
| `verify:core` / unittest 未过 | 停，报哪个用例；多为 Python 依赖没装全 → 核对 `engine/requirements.txt` |
| `/healthz` 连不上 | 看 `<安装目录>/engine/data/runtime/siqqis_core_supervisor.log` 与端口 8899 是否被占；不抢杀陌生进程 |
| 缺形象资产 | 报「无形象，将显示引导页」，**不算**失败（可用 `npm run sync-assets` 或形象包接入） |
| 没填模型 Key | 报 `/api/llm/ask` 返回 `503 model_not_configured`，引导去桌宠「对话 → 模型设置」填 Key |
| 需要管理员权限 | 停，交给用户，不自行提权 |
| 需要下载权重 / 装外部工具 | 停，先请求**单独授权**（见 08） |
| 任何一步结果不确定 | 按「未完成」报，可重试；不按「成功」报 |

---

## 08 本文件不授权的事

安装授权**仅覆盖**「把程序装好、启动、能验证」。以下每一项都需要**单独**同意：

- 安装外部工具链（See-through / PSD2Live / 图像服务）与下载模型权重
- 调用用户配置的付费图像/模型 API
- 读用户指定目录以外的文件（连仓只登记你显式给出的路径，且只读 git 元数据）
- 创建定时任务、后台常驻、开机自启
- 覆盖或删除已有形象包

---

## 09 数据与后端速查（排障用）

| 项 | 位置 / 值 |
|---|---|
| core 监听 | `127.0.0.1:8899`（`siqqis-core` 剖面，38 路由；仅回环） |
| 健康检查 | `GET http://127.0.0.1:8899/healthz` → `profile=siqqis-core`、`routes=38` |
| 核心调度 | 进程内 `core_scheduler`（8 条产品硬不变量 + PATROL-7/33/40 + RSI 五相位）；状态 `engine/data/runtime/siqqis_core_scheduler_state.json` |
| 数据根 | `engine/data/`（SQLite 单库 `siqqis_core.db`、`runtime/`、`logs/`、`model_config.json`） |
| 监督器 | `engine/scripts/ops/siqqis_core_supervisor.py`（单实例锁 `engine/data/runtime/siqqis_core_supervisor.lock`；日志 `siqqis_core_supervisor.log`） |
| 活动证据 | `<安装目录>/engine/data/runtime/pet_activity.json`（hook 写，桌宠读） |
| 身体窗口（可选 legacy，桌宠不需要） | `python launch.py` → `http://127.0.0.1:8888/` |
| 关闭自动拉起 core | 环境变量 `SIQQIS_CORE_AUTOSTART=off` |
| 覆盖 core 根（高级） | `SIQQIS_CORE_HOME=<另一安装目录>`（需含 `engine/scripts/ops/siqqis_core_supervisor.py`） |

---

## 10 一句话摘要（给 Agent 的执行提示）

> 先确认用户明确说了「装」→ 核 Node ≥20 / Python ≥3.10 → 解包/克隆到 `D:\siqqis` → `npm install` + `pip install -r engine/requirements.txt` → 报 installed → `npm run verify` + `python scripts/verify_engine.py` + `npm run verify:core` → 报 loaded → `npm test` + 启动 + `curl http://127.0.0.1:8899/healthz` → 报 verified → 引导桌宠「对话 → 模型设置」填 Key → 需要时 `install_hook.py` 接 IDE → 需要时在桌宠「项目」面板登记连仓（或 `repo_link.py add`）。三档逐条报，缺一档就是没装完。
> 要「接 IDE」走 `HOOK_INSTALL_CONTRACT.md`；要「装形象」走 `ASSET_IMPORT_CONTRACT.md`；要「生成形象」走 `TOOLCHAIN_CONTRACT.md`。**缺件就报缺什么，不假报可用。**
