# 品牌中立化契约 · Brand Neutrality Contract（W1 冻结）

> 状态：active · 2026-12-25（W1 冻结，0.4.0 已执行并验证 0 命中） · 适用仓：`F:\siqqis`（产品核心）与 `F:\SiqqisPet`（桌宠壳）
> 依据：`PLAN_2026_12_25_SIQQIS_DUAL_REPO_FULL_SYNC_DEBRAND.md §3`
> 纪律：禁止无脑全局 `sed`；必须按 token 边界 + AST/import 图 + 编译/启动冒烟验证。

## 0. 记号约定（避免扫描器自指命中）

本文件描述三个违禁词，但不直书原文（否则契约自身会被扫描器判为命中）。图例：

- `⟨B1⟩` = 违禁词 #1（拉丁串 `dawang`+`shan`，大小写不敏感）
- `⟨B2⟩` = 违禁词 #2（拉丁串 `a`+`ios`，大小写不敏感）
- `⟨B3⟩` = 违禁词 #3（三汉字 `大`+`王`+`山`）

## 1. 违禁词（大小写不敏感，含文件/目录名）

| 记号 | 匹配口径 |
|---|---|
| `⟨B1⟩` | 子串大小写不敏感（首字母大小写均拦） |
| `⟨B2⟩` | 子串大小写不敏感（全大写/全小写/混合均拦） |
| `⟨B3⟩` | 精确字面量 |

不含 `⟨B2⟩` 子树串的英文词（如 `chaos`）不受影响；替换仍必须走词元边界，避免误伤。

## 2. 替换策略

| 旧 | 新（产品仓统一） |
|---|---|
| `⟨B1⟩`（路由/服务/目录/文件名） | `siqqis`（`/api/siqqis/*`、`services/siqqis`、`siqqis_router.py` 等） |
| `⟨B2⟩`（Python 包名） | `siqqis_core`（`engine/siqqis_core/src/siqqis_core`） |
| `⟨B2⟩_*` 桥文件名 | `feedback_bridge.py` / `metrics_bridge.py`（`database/bridges/`） |
| `⟨B2⟩_*` 环境变量 | `SIQQIS_*` |
| `⟨B2⟩__*` SQLite 表 | `feedback_events` / `hourly_agg` / `metric_snapshots` / `daily_agg` |
| `⟨B3⟩`（文案/注释） | `硅炁` / `核心` / `系统`（按语义替换） |
| `⟨B2⟩` 大写（文档内） | `硅炁` / `核心`（按语义替换） |

## 3. API 路由契约（产品 core 15 路由 + 1 补充）

| 旧（母仓现役） | 新产品路由（`F:\siqqis` core） |
|---|---|
| `GET /healthz` | `GET /healthz`（profile 仍 `siqqis-core`） |
| `GET /api/siqqis/observation` | `GET /api/siqqis/observation` |
| `GET /api/⟨B1⟩/skyeye` | `GET /api/siqqis/skyeye` |
| `GET /api/⟨B1⟩/vitals` | `GET /api/siqqis/vitals` |
| `GET /api/⟨B1⟩/firewall/situation` | `GET /api/siqqis/firewall/situation` |
| `GET /api/⟨B1⟩/evolution/pending` | `GET /api/siqqis/evolution/pending` |
| `POST /api/⟨B1⟩/evolution/accept/{suggestion_id}` | `POST /api/siqqis/evolution/accept/{suggestion_id}` |
| `POST /api/⟨B1⟩/evolution/reject/{suggestion_id}` | `POST /api/siqqis/evolution/reject/{suggestion_id}` |
| `POST /api/⟨B1⟩/chat/stream` | `POST /api/siqqis/chat/stream` |
| `GET /api/king/outbox` | `GET /api/siqqis/outbox` |
| `POST /api/king/outbox/{item_id}/ack` | `POST /api/siqqis/outbox/{item_id}/ack` |
| `POST /api/king/outbox/ack-all` | `POST /api/siqqis/outbox/ack-all` |
| `POST /api/king/outbox/ack-batch` | `POST /api/siqqis/outbox/ack-batch` |
| `POST /api/king/outbox/restore-batch` | `POST /api/siqqis/outbox/restore-batch` |
| `GET /api/king/outbox/stream` | `GET /api/siqqis/outbox/stream` |
| `GET /api/chat/history`（pet 代理需要） | `GET /api/siqqis/chat/history` |
| `POST /api/llm/*`（chat 推理后端，0.4.1 起由 core 自带） | `POST /api/llm/ask`、`POST /api/llm/think-stream` |

产品仓 tracked 文本中不得出现旧路由字符串（旧 `⟨B1⟩` 前缀、`/api/king/outbox`、`/⟨B2⟩` 页面前缀）。
core 路由实现：显式 `siqqis_core_router.py`，只 import core 所需 body，不再整包 import 21 个服务文件。

## 4. 环境变量契约（产品仓只认 `SIQQIS_*`）

| 旧 | 新 |
|---|---|
| `PET_⟨B1⟩_URL` | `SIQQIS_CORE_URL`（默认 `http://127.0.0.1:8899`） |
| `PET_CORE_PORT` / `⟨B2⟩_ADMIN_PORT` | `SIQQIS_CORE_PORT`（默认 8899） |
| `PET_CORE_AUTOSTART` | `SIQQIS_CORE_AUTOSTART` |
| `PET_CORE_URL` | `SIQQIS_CORE_URL` |
| `PET_ACTIVITY_ROOT` | `SIQQIS_ACTIVITY_ROOT` |
| `SIQQIS_CORE_HOME` | 保留；移除 `⟨B2⟩_HOME` 兜底 |
| `PET_CORE_PYTHON` / `SIQQIS_CORE_PYTHON` | `SIQQIS_CORE_PYTHON` |
| `⟨B2⟩_CORE_STORE_BACKEND` | `SIQQIS_CORE_STORE_BACKEND` |
| `⟨B2⟩_CORE_STORE_DB` | `SIQQIS_CORE_STORE_DB` |
| `⟨B2⟩_SERVE_PROFILE` | `SIQQIS_SERVE_PROFILE`（产品默认 `siqqis-core`） |
| `⟨B2⟩_FIREWALL_ADMIN_TOKEN` | `SIQQIS_FIREWALL_ADMIN_TOKEN` |
| `ONETAKE_*` / `DATA_PATH` 旧环境变量名 | `SIQQIS_*` / `SIQQIS_DATA_PATH`（统一前缀；旧名读取清零） |
| `PET_PORT` | `SIQQIS_PET_PORT` |

## 5. 包 / 目录 / SQLite 命名

- `engine/⟨B2⟩/` → `engine/siqqis_core/`；`engine/⟨B2⟩/src/⟨B2⟩/` → `engine/siqqis_core/src/siqqis_core/`
- `services/⟨B1⟩/` → `services/siqqis/`
- `api/⟨B1⟩_router.py` → `api/siqqis_router.py`
- `king_console/` → `console/`（如产品保留）
- SQLite 表：`⟨B2⟩__feedback_events` → `feedback_events`、`⟨B2⟩__hourly_agg` → `hourly_agg`、`⟨B2⟩__metric_snapshots` → `metric_snapshots`、`⟨B2⟩__daily_agg` → `daily_agg`；`core_*` 不变；`_siqqis_migration_meta` 不变。
- 数据文件：`data/siqqis_core.db`、`data/runtime/siqqis_core_supervisor.lock`、`siqqis_core_scheduler_state.json` 保持中性。

## 6. 法务例外规则

- 仅当 `LICENSE` / `NOTICE` / 第三方许可声明因许可法务必须保留原始归属字样时允许例外，且须：
  1. 集中登记在 `scan_purity.py` 的 `ALLOWLIST`（路径 → 法务必要性理由）；
  2. 不得为凑零命中删除法定版权声明。
- 本仓现状：`LICENSE` / `NOTICE` 经核对不含违禁词，**当前无需法务例外**（ALLOWLIST 为空）。

## 7. 扫描器与门禁

- `F:\siqqis\scan_purity.py`：默认扫用户面；`--include-engine` 扫全仓（含 engine/social）；大小写不敏感拦三词 + 路径名；`--self-test` 正负对照。
- `release_check.py` 接入 `scan_purity.py --include-engine`。
- `F:\SiqqisPet\scripts\scan_purity.mjs`：等价扫描（全仓文本 + 路径名），`npm run purity`。
- 验收口径：两仓 tracked 文本三词 = 0（白名单并列明）；扫描器正负对照通过。
