# 0.4.0 同步基线（双仓全量同步 + 品牌中立化）

> 状态：已落地 · 2026-12-25
> 方案：`PLAN_2026_12_25_SIQQIS_DUAL_REPO_FULL_SYNC_DEBRAND.md`（上游治理仓）
> 配套明细：[SYNC_BASELINE_0.4.0_INVENTORY.tsv](SYNC_BASELINE_0.4.0_INVENTORY.tsv)（53 项能力/文件落点）
> 品牌契约：[BRAND_NEUTRALITY_CONTRACT.md](BRAND_NEUTRALITY_CONTRACT.md)
> 纪律：先同步能力再改品牌；只增量同步不覆盖既有定制；不伪造绿色；缺证据标 UNKNOWN。

## 1. 基线

| 仓 | 基线 | 工作分支 | 本次提交 |
|---|---|---|---|
| 上游治理仓（只读源） | `15a9a8fc` | —（不回改） | — |
| `F:\siqqis`（产品核心） | `61024fe` | `sync/siqqis-0.4.0` | W1 `057b080` / W2 `368604b` / W3 `9fdfb1f` / W5 `1af1b7c` / W6（本文件） |
| `F:\SiqqisPet`（桌宠壳） | `2d62b1d` | `sync/pet-0.4.0` | W1 `fefb415` / W4 `bd7a00f` / W6 |

备份（上游运维目录 `backups/siqqis_sync_20261225/`）：两仓 git bundle、`siqqis_core.db` 副本（sha256 `7902ea97…`）、桌宠旧 `launcher.env`、回滚清单 `w2_cutover_rollback_20261224.json`。

## 2. 能力落点矩阵（上游能力 × 本仓落点 × 验收证据）

| 能力 | 本仓落点 | 验收证据 |
|---|---|---|
| core 剖面启动入口（`--profile siqqis-core`） | `engine/siqqis_core/src/siqqis_core/api/serve.py` | `/healthz` 200 `profile=siqqis-core routes=16`；`tests/test_core_profile.py` |
| 显式 core 路由（只 import core 所需 6 个体） | `engine/siqqis_core/src/siqqis_core/api/siqqis_core_router.py` | `test_core_profile`：16 路由、full router 未加载、8 个 dev body 未加载 |
| core 后台调度（产品硬不变量 + PATROL-7/33/40 + RSI 五相位） | `.../services/siqqis/core_scheduler.py` | 调度 state `cycles=4`、`rsi={evo_step:triage:verify:method_cadence:intent}=0`、`health_rc=0`、`feedback_rc=0` |
| SQLite 单库桥（feedback/metrics/rules） | `engine/database/bridges/{feedback,metrics,rules}_bridge.py` | 哨兵 `clean_live drift=0 growth=1`（`SIQQIS_CORE_STORE_BACKEND=sqlite`） |
| SQLite 表名去前缀 + 迁移脚本 | `engine/scripts/governance/migrate_core_table_names.py` | `--apply --update-reports` 4 表 renamed，行数 `16347/9878/4154/766` 前后一致，报告落 `engine/data/governance/siqqis_core_table_rename_report.json` |
| 只读哨兵（8 表） | `engine/scripts/governance/siqqis_core_store_sentinel.py` | 预检 `store_sentinel clean_live tables=8 drift=0` |
| 单实例/崩溃拉起监督器 | `engine/scripts/ops/siqqis_core_supervisor.py` | 桌宠拉起：supervisor pid→core 子进程；杀 core 子进程后 0.5s restarted / 2.7s healthy（`crash_recovery.json`） |
| 资源预算探针（4 硬预算） | `engine/scripts/governance/siqqis_resource_budget_probe.py` | PASS：RSS 674.9–695.97MB ≤1228.8、CPU 0.0%、族=1、5432/8099/8888 无监听 |
| 产品硬不变量配置 / 巡逻面 / 医生面 / 预算 / RSI纪元 / 品牌 | `engine/config/siqqis_*.json`、`engine/config/rsi_evaluator_epoch.json` | `verify_engine.py` ok；配置内品牌字段中立化 |
| 收件箱统一写状态机 + JSON 单一写口 | `engine/scripts/agent/inbox_write.py`、`agent_inbox_utils.py`、`evolution_lineage.py`、`services/siqqis/outbox_body.py` | 模块导入/编译通过；outbox 路由 `/api/siqqis/outbox*` 200 |
| 观测/对话/身体/平台活动/天眼/防壁 | `engine/siqqis_core/src/siqqis_core/services/siqqis/*` | core 路由实测 200（observation/skyeye/vitals/firewall/evolution/outbox/chat/history） |
| 产品侧预检（7 项） | `scripts/siqqis_release_preflight.py` | 实时运行 **PASS 7/7**（`preflight_live.json`） |
| 产品侧本机验收（8 项） | `scripts/siqqis_release_acceptance.py` | 实时运行 **PASS 8/8**（`acceptance_live.json`） |
| 桌宠接线（Electron 自拉本仓 core 8899） | `F:\SiqqisPet`：`launcher.env`、`core_lifecycle.js`、`embodiment_bridge.js`、`main.js` | 桌面启动→electron(30036)→supervisor(59624)→core 8899；`/api/pet/embodiment` `state=connected base_url=http://127.0.0.1:8899`；ESTABLISHED 连接 7 条（`w4_pet_integration.json`） |

## 3. 品牌中立化（W1→W9 扫描器口径）

| 项 | 基线（2026-12-25 前） | 完成态 |
|---|---:|---:|
| `F:\siqqis` tracked 文本命中（token#1/token#2/token#3） | 1598 / 4881 / 216（822 文件） | **0 / 0 / 0** |
| `F:\siqqis` 路径名命中 | 324（279 路径） | **0** |
| `F:\SiqqisPet` tracked 文本命中 | 297（48 文件） | **0** |
| `scan_purity.py --include-engine` | 未拦 token#1/#3 | 拦三词（大小写不敏感）+ 路径名 + 正负对照；**purity ok** |
| 桌宠 `npm run purity` | 无 | **purity ok** |

命名落点：包 `siqqis_core`；路由 `/api/siqqis/*`；env `SIQQIS_*`；表 `feedback_events`/`hourly_agg`/`metric_snapshots`/`daily_agg`；桥 `feedback_bridge.py`/`metrics_bridge.py`/`rules_bridge.py`；路由实现 `api/siqqis_router.py` + `api/siqqis_core_router.py`；`services/siqqis/` 合并原 21 个服务文件。
法务例外：`LICENSE`/`NOTICE` 经核对不含违禁词，`ALLOWLIST` 为空（无需例外）。

## 4. 验收记录（2026-12-25 实测）

```text
# F:\siqqis
python -m compileall -q engine                         -> rc=0
python scripts/verify_engine.py                       -> engine ok (rc=0)
python -m unittest discover -s tests -q               -> Ran 15 tests OK
python scan_purity.py --self-test                     -> purity self-test ok
python scan_purity.py --include-engine                -> purity ok (0 hits)
git grep -nI -iE "<3 tokens>"                         -> 0 files
git ls-files | grep -iE "<3 tokens>"                  -> 0
cd social && npm test                                 -> tests 193 pass 0 fail
python scripts/siqqis_release_preflight.py --json     -> PASS 7/7
python scripts/siqqis_release_acceptance.py --json    -> PASS 8/8
python install.py --dry-run/real install              -> 1549 files 31,807,845 B; target verify_engine + purity ok; clean boot /healthz 200 (16 routes)

# F:\SiqqisPet
node scripts/scan_purity.mjs --self-test && scan     -> ok / 0 hits
npm test                                             -> 51 pass 0 fail
npm run verify                                       -> RESULT PASS
真机联调：桌宠→core_lifecycle→F:\siqqis supervisor 8899→/healthz 200→/api/pet/embodiment connected→调度 cycles=4 RSI 五相位 rc=0→资源预算 PASS→崩溃恢复 0.5s
```

## 5. 已知偏差 / 诚实说明（不补绿）

1. ~~**`product_invariants_probe` 在纯产品运行时为 honest fail**~~ → **0.4.1 已收口**：8 条硬不变量改写为产品自包含判据（见 §7），调度周期 `invariants pass 8/0`。
2. ~~**`launch.py` 仍保留 8888 身体窗口 + 8099 生命服务旧形态**~~ → **0.4.1 已收口**：`launch.py` 先 ensure core 8899（supervisor），再起身体窗口 8888；不再启动 8099 守护进程（见 §7）。
3. ~~**`F:\SiqqisPet` `pet_status_route.check.mjs` 在本机计时失败**~~ → **0.4.1 已修**：`process_probe.js` 失败(null)结果也进 TTL 缓存，重读 0ms；`pet_status_route.check.mjs` PASS，`npm run verify:release` 全绿。
4. **桌宠启动器 `硅炁桌宠.exe` 二进制未重编译**（源码 `PetLauncher.cs` 已中立化）；二进制不含扫描范围文本。
5. **同步源清单**含上游旧路径，保存在上游运维证据目录 `backups/siqqis_sync_20261225/evidence/SIQQIS_SYNC_MANIFEST_20261225.json`（不入产品仓，保持产品仓 0 命中）。

## 6. 回滚要点（中立占位）

- 产品核心：`git -C F:\siqqis checkout <baseline-branch-or-61024fe>`（或从 `backups/siqqis_sync_20261225/siqqis_61024fe.bundle` 恢复）；`engine/data/siqqis_core.db` 如需回退，用同目录 `siqqis_core.db.pre_table_rename.bak`（旧表名前缀）。
- 桌宠壳：`git -C F:\SiqqisPet checkout 2d62b1d`；`launcher.env` 用 `backups/siqqis_sync_20261225/SiqqisPet_launcher.env.bak` 覆盖（旧接线：`SIQQIS_CORE_HOME` 指向上游治理仓、`SIQQIS_CORE_URL` 8899）。
- 具体上游路径与旧 `launcher.env` 值见上游运维目录 `backups/siqqis_sync_20261225/ROLLBACK_SYNC_0.4.0.md` 与 `data/runtime/w2_cutover_rollback_20261224.json`（含旧启动项与旧 env 行）。

## 7. 0.4.1 收口（2026-12-25）

- **自包含硬不变量**：`product_invariants_probe.py` 8 条判据全部基于产品自有信号（SQLite/磁盘/数据根/声明清单/core 路由契约/调度 state/反馈表/监督器与回环）；调度周期 `invariants pass 8/0`、`probe_rc=0`。语义表见 `docs/design/CORE_RUNTIME.md §5`。
- **launch.py 单软件化**：`ensure core 8899（supervisor）→ body window 8888`；无 8099 守护路径；`/api/siqqis/health` 报 `core_service/core_port/...`。实跑冒烟（独立端口 `SIQQIS_PORT=18888` / `SIQQIS_CORE_PORT=18899`）通过。
- **core 内置最小 LLM 路由**：`/api/llm/ask`、`/api/llm/think-stream`（core 16 → 18 路由）；chat 默认后端指向 core 自身；未配置模型诚实 503/SSE error。
- **桌宠探针失败缓存**：`process_probe.js` null 结果 TTL 缓存；`pet_status_route.check.mjs` PASS。
- **验收门禁**：`scheduler_freshness` 增加 `invariants pass 8/0`；`scripts/release_check.py`、`scan_purity.py --include-engine`、`verify_engine.py` 全绿；preflight 7/7 与 acceptance 8/8 复跑通过。

## 8. 0.4.2 补记（2026-12-25）：core LLM 接入 API 配置中心

- `llm_router.resolve_model_config` 新增「API 配置中心」解析：`data/gateway/configs.json` 模型卡 + Fernet 凭证解密（同上游 EncryptionService 口径），默认卡取 `config/sub_brain.py::SUB_BRAIN_CONFIG_ID`（`dashscope_1789791881836` / deepseek-v4.1-flash）；`SIQQIS_MODEL_*` 保留为最高优先显式覆盖。
- 实机联调：`/api/llm/ask` 与 `/api/siqqis/chat/stream` 经 core 8899 用配置中心既有模型跑通（`evidence/live_model_center_0.4.2.json`，不记录密钥）。
- 设计细节：`docs/design/CORE_RUNTIME.md §2.1 / §3`。

## 9. 0.4.3 补记（2026-12-25）：发行产品模型配置 = 桌宠前端输入（不带 Key）

- 定调：两产品仓为发行产品，**不携带任何 API Key**；模型由用户在桌宠左栏「模型」面板填写（API Key / 模型名 / Base URL / Provider），保存在本机 `engine/data/model_config.json`（gitignore、不进 payload、不回显）。
- 产品核心：新增 `siqqis_core/model_config.py` 统一解析链（env 覆盖 → 本机 `model_config.json` → 配置中心卡片兼容）；`launch.py` health 增 `model_source`；`local_llm_client` 无 `api_gateway` 时回落本机用户模型配置（RSI 等后台调用可用）。
- 桌宠壳：新增 `apps/pet/embodiment/model_config.js`（纯 Node 存取/校验，密钥不回显）+ `GET/POST /api/pet/model-config` 本机写闸门 + 左栏「模型」面板 + 契约 `docs/ui/MODEL_CONFIG_CONTRACT.md` + 测试与 verify 门。
- 验证：见 `backups/siqqis_sync_20261225/evidence/live_pet_model_config_0.4.3.json`（零 env 经桌宠面板写入 → chat + RSI 调用真机通过 → 清除后诚实回到 503）。
