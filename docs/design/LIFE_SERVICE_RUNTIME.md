# 生命服务运行设计

> 状态：0.4.1 实施基线 · 2026-12-25（0.1.x 基线为 8099 守护形态；0.4.x 收拢为单软件 core 8899）
> 适用：个人自用版 siqqis
> 单软件运行时细节：[CORE_RUNTIME.md](CORE_RUNTIME.md)

## 1. 一条铁律

**一个用户 = 一个生命 = 一个核心服务 = 一个数据根。**

- **核心服务（core）**：`siqqis-core` 剖面，常驻后台，默认只监听回环 `127.0.0.1:8899`，承载数据层（SQLite 单库）、后台调度（产品硬不变量 + 有界 RSI 五相位）、收件箱/演化/观测/聊天等公开接口，由单实例监督器 `engine/scripts/ops/siqqis_core_supervisor.py` 托管。
- **身体窗口**：打开身体页、接收交互、展示投影。默认端口 `8888`（`launch.py` 提供；桌宠壳为另一消费面）。
- 窗口可以关闭；core 不随窗口退出。桌宠壳拉起 core 时，壳退出会收尾自己拉起的 supervisor。
- 不为公开聊天另造第二套记忆。个人版要的是连续自我。
- 0.4.x 起**不再拉起 8099 `king_agent_daemon` 生命守护进程**；后台周期任务并入 core 进程内 `core_scheduler`。

core 的独立性是保活设计：IDE 关闭、浏览器关闭、窗口重启，生命仍在。
它不是第二个主权，也不允许同一台机器同时跑两个不同数据根的核心服务（单实例锁 + 端口检查）。

## 2. 拓扑

```
开机 / 登录
└─ 桌宠壳（主路径；或 launch.py 作为宿主插件入口）
   └─ 单实例监督器 supervisor（锁 engine/data/runtime/siqqis_core_supervisor.lock）
      └─ 核心服务 siqqis-core 127.0.0.1:8899（/healthz + 15 条 /api/siqqis/* + 2 条 /api/llm/*）
         ├─ SQLite 单库 engine/data/siqqis_core.db（8 表 + 视图）
         ├─ core_scheduler（硬不变量 + PATROL-7/33/40 + RSI 五相位）
         └─ 观测 / 体征 / 防壁 / 演化 / 收件箱 / 对话 投影

身体窗口 127.0.0.1:8888（可关可开；宿主插件入口）
├─ /                           身体页（ui/）
├─ /api/siqqis/body|growth|chat* 公开投影
└─ /api/siqqis/health          核心服务在线状态
```

`launch.py` 的职责（0.4.1）：

1. 确认本仓 core 在 `SIQQIS_CORE_PORT`（默认 8899）在线（`/healthz` `profile=siqqis-core`）；
2. 不在线则 detached 启动本仓 supervisor 并等待健康（端口被非本仓进程占用 → 报错提示，不抢杀、不混数据根）；
3. 启动身体窗口；
4. 窗口退出不终止 core。

## 3. 启动与保活

### 3.1 默认行为

- `python launch.py`：确保 `8899` core 在线，然后启动 `8888` 身体窗口。
- core 已在线且 `/healthz` 为 `siqqis-core`：直接 attach。
- core 端口被外部进程占用且非本仓 core：报错并提示改端口（`SIQQIS_CORE_PORT`），不误杀。
- core 不在线：以 detached 方式启动 `engine/scripts/ops/siqqis_core_supervisor.py --port <core_port>`，日志落 `engine/data/runtime/siqqis_core_supervisor.log`。

### 3.2 环境变量

| 变量 | 默认 | 含义 |
|---|---|---|
| `SIQQIS_PORT` | `8888` | 身体窗口端口 |
| `SIQQIS_CORE_PORT` | `8899` | core 核心服务端口（仅回环） |
| `SIQQIS_CORE_URL` | `http://127.0.0.1:8899` | core 访问地址（桌宠/预检/验收共用） |
| `SIQQIS_CORE_HOME` | 本仓根 | 桌宠壳定位 supervisor 的产品仓根 |
| `SIQQIS_CORE_STORE_BACKEND` | supervisor 默认 `sqlite` | 数据桥后端 |
| `SIQQIS_CORE_STORE_DB` | `engine/data/siqqis_core.db` | SQLite 单库路径 |
| `SIQQIS_CORE_SCHEDULER` | 开 | `off` 关闭 core 后台调度 |
| `SIQQIS_HOME` | `engine/` | 数据根；身体窗口/调度共用 |
| `SIQQIS_NO_CORE_SERVICE` | 空 | 开发用：不自动拉起 core |
| `SIQQIS_ALLOW_FOREIGN_CORE` | 空 | 开发用：允许 attach 非本仓 core |

### 3.3 单实例

- 身体窗口使用命名文件锁 `siqqis-ui`，重复启动直接退出并提示已有窗口。
- core 由 supervisor 原子锁 `engine/data/runtime/siqqis_core_supervisor.lock` 保证单实例；第二实例同锁启动被拒绝并报 owner pid/port。
- 端口被无关进程占用时，启动器明确失败；禁止 `taskkill` 无关进程。

### 3.4 模型配置

独立生命服务不依赖内部 API Gateway。通过环境变量配置模型：

| 变量 | 含义 |
|---|---|
| `SIQQIS_MODEL_ENDPOINT` | OpenAI 兼容端点，例如 `http://127.0.0.1:11434` 或完整 `/v1/chat/completions` |
| `SIQQIS_MODEL_NAME` | 模型名 |
| `SIQQIS_MODEL_API_KEY` | 云端密钥；本地模型可留空 |
| `SIQQIS_MODEL_PROVIDER` | `openai_compatible` / `ollama` / `vllm` 等 |

密钥只放本机环境或私有环境文件，不写入仓库。

### 3.5 安装

```bash
python install.py --host qoder
# 或
python install.py --host cursor
python install.py --host generic --target <宿主扩展目录>
```

安装器行为：
- 校验 `siqqis.plugin.json` 与 payload 完整性；
- 复制 launcher、UI、engine、adapters、公共脚本到宿主目录；
- 升级时保留 `engine/data`、`engine/logs`、`engine/_hot_data` 等运行数据；
- 目标非空且无安装回执时拒绝覆盖，除非显式 `--force`；
- 写入 `.siqqis-install.json` 回执；
- 安装后运行 `scripts/verify_engine.py`；失败返回非 0。
- 宿主扩展 API 注册尚未验证，回执中明确写 `host_registration: not_verified`。

### 3.6 开机自启

桌宠壳场景由启动器/桌面快捷方式负责拉起（壳自拉 core）；`launch.py` 只负责本次运行的 ensure + attach。
窗口关闭、IDE 关闭、终端关闭都不影响 core。

## 4. 数据根

- 身体、聊天、核心服务必须使用同一个数据根。
- 默认 `engine/`；数据落 `engine/data/`（SQLite 单库、治理报告、runtime 状态/锁/日志）；可通过 `SIQQIS_HOME` 指向外部目录。
- 种子数据与运行数据分目录；运行数据不进 git。
- 升级只替换代码，保留数据根；升级前备份。
- 0 是 0；缺测是 `null` / `missing` / `stale` / `partial`，不得用 0 冒充。

## 5. 公共聊天能力阶梯

| 阶段 | 能力 | 验收 |
|---|---|---|
| M1 | 问答、记忆承接、流式回复 | 当前公开流 |
| M2 | 工具进度可见、高危动作确认、结果回执 | 公开事件包含工具调用/结果与确认条；确认后继续 |
| M3 | 自主执行、权限档位、审计日志 | 用户可选 `readonly / confirm / full` |

个人版可以有全权模式；默认保留高危确认，防止模型误判或外部内容提示注入造成主人损失。
这不是防外人，是保护主人。

## 6. 公开投影契约

- 内部治理、路由、trace、评分、路径、模型密钥不出用户面。
- 思考只显示通用状态，不直出内部推理原文。
- 工具事件以公共标签暴露：`工具` / `完成` / `未完成`。
- 确认状态暴露 `needs_confirmation` / `needs_continue`，让身体窗口能完成动作闭环。
- 产物只暴露数量与公共名称，不暴露本机路径。

### 6.1 单一数据源与静态性能

- `/api/siqqis/situation` 在公开页只由 live poll 拉取一次；顶层态势与 body 卡片共用同一响应，禁止再开第二条 situation 轮询。
- 静态资源由 `launch.py` 启用 GZip；入口 HTML `no-cache`，构建资源 `max-age=3600`。
- FPS 降级胶囊只在真实低帧率时出现，不作为装饰。

## 7. 打包与可复现

- engine 是构建产物，不允许手改。
- 公开 bundle profile 必须包含核心与 daemon 的完整导入闭包，包括：
  - `services/model_usage_observability.py`
  - `daemon/dispatch_review_longrun.py`
  - `siqqis_core/src/siqqis_core/api/serve.py`、`api/siqqis_core_router.py`
  - `scripts/ops/siqqis_core_supervisor.py`
- 构建烟测：
  1. `python engine/king_agent_daemon.py --help` 无缺模块；
  2. core `/healthz` 200（`profile=siqqis-core`）；
  3. 身体窗口 `/api/siqqis/body` 200；
  4. 聊天 `/api/siqqis/chat/history` 200；
  5. 同一数据根下 body、chat、core 的 health 一致。
- 纯度扫描：`scan_purity.py` 默认扫用户面；`--include-engine` 扫全仓（含 engine）并作为 `release_check.py` 门禁（三词大小写不敏感 + 路径名，0 命中）。
- 本地验证：
  - `python scripts/verify_engine.py`：engine 文件、launch 语法、daemon 导入闭包
  - `python scripts/audit_release.py`：UI 调用与 engine 路由覆盖
  - `python scan_purity.py --include-engine`
  - `python scripts/siqqis_release_preflight.py` / `python scripts/siqqis_release_acceptance.py`
  - `python scripts/release_check.py`

## 8. 验收清单

- [x] 桌宠启动 → 自拉本仓 core 8899 → `/healthz` 200 → 具身桥 `connected` → 调度 cycle（RSI 五相位 rc=0）→ 资源预算 PASS → 崩溃恢复（0.5s 重启）。
- [x] `launch.py`：确保 core 8899 在线后起身体窗口 8888；不再启动 8099 守护进程（独立端口实跑冒烟）。
- [x] 关闭身体窗口后，core 仍存活；重新打开窗口可 attach。
- [x] 重复启动窗口不产生第二个实例；core 第二实例被 supervisor 锁拒绝。
- [x] core 端口被无关进程占用时不误杀、不混数据根，报错可读。
- [x] 身体、聊天、core 使用同一 `SIQQIS_HOME`（`state_file_split` 硬不变量）。
- [x] 产品硬不变量 8 条自包含（product invariants probe），调度周期 `invariants pass 8/0`。
- [x] 公开聊天可见工具进度与高危确认，确认后能继续。（投影契约已测，真实执行待验）
- [ ] 0 与缺测在身体页、聊天、API 中不混淆。（身体页已验，API schema 待统一）
- [x] bundle refresh 后 daemon 导入烟测仍通过。
- [x] 用户面与 engine 内部纯度扫描通过。
