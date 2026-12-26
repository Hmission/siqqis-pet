# 0.3.0 同步基线对照（P0）

> 状态：P0 已完成 · 2026-12-18 · 发行仓基线 `main @ 85bc873` · 上游治理仓只读基线 `6a3fc538`（工作树；路径已按品牌中立化重命名）
> 配套明细：[SYNC_BASELINE_0.3.0_INVENTORY.tsv](SYNC_BASELINE_0.3.0_INVENTORY.tsv)（303 条逐文件可复核）
> 纪律：只做对照与定性，本波不改功能代码；P1 安装防呆、P2 能力同步按本表执行。

## 1. 总量对账

复跑口径：`siqqis` 的 `git ls-files engine` 共 **1570** 个跟踪文件，与 SIQQIS_CORE 对应路径逐文件比对；
先统一 CRLF→LF、去 BOM，再算哈希（避免把 Windows 换行差误报成内容漂移）。

| 项 | 数 | 说明 |
|---|---:|---|
| engine 跟踪文件 | 1570 | 对应关系：`engine/<x>` → `SIQQIS_CORE/<x>`（含 `engine/siqqis_core/src/siqqis_core` → `siqqis_core/src/siqqis_core`） |
| 内容一致 | 1259 | 80.2% |
| 内容不同（真实差异） | **303** | 逐文件清单见 INVENTORY.tsv |
| 仅换行/BOM/尾行差 | 101 | 未归一化时误报总数 404，归一后剔除 101 |
| siqqis 有、SIQQIS_CORE 无 | 8 | 见 §5 引擎独有文件 |
| 工作区未提交 | 8 改 + 2 新增引擎文件 + 1 未跟踪文档 | 见 §4 定性处置 |
| 现有测试 | `python -m unittest discover -s tests -q` → **7 tests OK** | 2026-12-18 实测 |
| 引擎自检 | `python scripts/verify_engine.py` → `engine ok` | 启动面/daemon import 闭包通过 |
| 纯净度 | `python scan_purity.py` → `purity ok` | 用户面零内部代号/母仓路径/密钥残留 |
| 安装载荷 | `payload_scope.iter_payload` → **1528 文件 / 31,051,879 B** | `social/`（72 文件）不在载荷内 |

### 303 条真实差异按目录分布

| 面 | 文件数 | 说明 |
|---|---:|---|
| `engine/scripts/**` | 182 | 治理/agent/hook/guardian 工具脚本（随载荷发布，但非生命服务核心运行链） |
| `engine/config/**` | 26 | 其中多为母仓私有治理配置（repo_registry/ide_hosts/hooks/starmap 等） |
| `engine/siqqis_core/static/js/**` | 16 | 12-17 文档命名替换 + 11-27 kernel feed 改动；多数不在身体页链路 |
| `engine/king_console/**` | 12 | 4 条已确认去品牌 + `app.py` 309 行发行专属改造 |
| `engine/siqqis_core/src/siqqis_core/services/**` | 13 | 生命服务核心面（见 §2） |
| `engine/utils/**` | 11 | 多为 11-28 IDE 规则路径迁移 |
| `engine/siqqis_core/src/siqqis_core/scripts/**` | 8 | 星图/治理脚本 |
| `engine/daemon/**` + `king_agent_daemon.py` | 5 | 2 个实质修复 + 2 个 11-28 路径漂移 + 1 个去品牌混合 |
| `engine/services/**` | 4 | 模型路由/本地模型健康/遥测缓存 |
| `engine/siqqis_core/src/siqqis_core/api/**` | 3 | `serve.py` 发行裁剪、`siqqis_router` 包根适配、`firewall_router` 修复 |
| 其他（规则/agents/auth/database/sdk/deploy/根脚本等） | 23 | 绝大多数为 11-28 W2/W3a 规则与 skills 路径迁移；`deploy/` 不入载荷 |

自动归类（仅作遍历索引，不是处置结论）：`SIQQIS_NEWER` 230 / `OTHER_REVIEW` 52 / `SANITIZE_BRAND` 21。
`SIQQIS_NEWER` 只表示 SIQQIS_CORE 末次提交日期晚于 siqqis 侧，不代表必须整文件覆盖。

## 2. 产品运行面逐项定性（P2 重点）

| 文件 | SIQQIS_CORE 侧变化 | 定性 | P2 处置 |
|---|---|---|---|
| `siqqis_core/src/siqqis_core/services/siqqis/platform_activity.py` | `a3523721`：working 态 T0 窗口 90s→30min（长回合不再判「未活动」） | **同步候选** | 直接同步修复（8 行） |
| `siqqis_core/src/siqqis_core/services/siqqis/chat_projection.py` | 返回体补 `data_source`/`empty_reason`；health_probe 改 `function_exists` | **同步候选** | 同步诚实envelope+探针，保留去品牌 |
| `siqqis_core/src/siqqis_core/services/siqqis/observation_projection.py` | 工作区已有（未提交，12-08 旧版：`file_exists` 探针、`audience=community`）；SIQQIS_CORE 版为 `function_exists` 探针 | **同步候选 + 发行配置** | P2 合入 SIQQIS_CORE 探针版本；`config/siqqis_observation.json` 保留 release 的 `community` 口径 |
| `siqqis_core/src/siqqis_core/services/siqqis/body_projection.py` | SIQQIS_CORE 已退役 `/api/siqqis/growth`；发行仓工作区仍保留该路由并 include 了 `observation_router` | **冲突项（需裁决）** | **不可直接覆盖**：发行 `ui/body.js`、`quickstart.json`、`siqqis.plugin.json` 仍消费 `growth`。建议 0.3.0 保留 growth 兼容路由并标 deprecated，同时把 `life`/`observation` 补进 quickstart/plugin 能力表，0.4.0 再迁 UI 后退场 |
| `siqqis_core/src/siqqis_core/api/firewall_router.py` | 2026-11-28 补 `_detector_block.empty_reason`（告警但无信号必须声明原因） | **同步候选** | 同步（32 行），与本地裁剪无冲突 |
| `siqqis_core/src/siqqis_core/services/siqqis/skyeye_body.py` | 11-24：天眼 60s 请求内缓存 + 深拷贝 | **同步候选（低优先）** | 可作为性能修复随批同步 |
| `services/model_router.py` | 12-09：小脑/副脑健康去掉实时性阈值（`latency_role=informational_only`）；宿主身份支持 `host_session_id` 精确匹配 | **同步候选** | 同步两处真实修复 |
| `services/siqqis_model_live_cache.py` | 12-09：指标补近端窗口 + `host/local` token 拆分 + `compass` | **同步候选** | 同步（依赖 model_usage_observability 字段，需一并核对） |
| `services/local_llm_client.py` | 12-09：本地模型调用治理（ADR-0376/0378 命名/入口规则） | **同步候选** | 同步并保留发行可运行默认值 |
| `daemon/health.py` | 12-09：主服务互保先看部署声明（未部署≠故障） | **同步候选** | 同步（与发行无 8001 形态兼容） |
| `daemon/llm.py` | SIQQIS_CORE 12-09 引入 `local_llm_capabilities` 归一化；siqqis 12-12 有本地裁剪 | **混合差异** | 手工合并：同步能力，保留发行去品牌/无 OneTake 适配 |
| `king_console/server_llm.py` | SIQQIS_CORE 12-09 本地模型/身份改动；siqqis 侧有 4 处去品牌 | **混合差异** | 手工合并，禁止整文件覆盖 |
| `king_console/app.py` | siqqis 12-12：8099 原生挂载 SIQQIS_CORE 域路由 + 补 `/api/siqqis/life` + 拆 8888 转发帘 + 去品牌 | **发行专属适配（保留）** | 禁止被 SIQQIS_CORE 覆盖；后续同步只做外科手术式增量 |
| `siqqis_core/src/siqqis_core/api/siqqis_router.py` | siqqis `_PACKAGE_ROOT` 推导（发行包目录为 `kernel` 时模块 ID 路径适配） | **发行专属适配（保留）** | 禁止被 SIQQIS_CORE 覆盖 |
| `siqqis_core/src/siqqis_core/api/serve.py` | siqqis 裁剪 ADR-0414 自动重载/管理控制与私有挂载 | **发行专属适配（保留）** | 禁止被 SIQQIS_CORE 覆盖 |
| `requirements.txt` | 12-09/12-12 依赖口径差异 | **待核对** | P2 核实是否缺依赖，不整文件覆盖 |
| `siqqis_core/src/siqqis_core/services/siqqis/life_chain_body.py` | SIQQIS_CORE 补 freshness/empty_reason；路径 upstream 修正 | **同步候选** | 同步诚实 envelope + manifest 路径 |
| `config/sub_brain.py`、`config/port_service_registry.json` 等 | 本地模型单一源；port_service_registry 工作区已删 8001 OneTake 条目 | **按发行口径处理** | 保留发行版（去 OneTake、无 8001）；只同步模型配置能力，不带私有密钥/母仓地址 |
| `engine/siqqis_core/static/js/**`、`king_console/web_ui/**` | 多为文档命名/星图控制台改动 | **低相关** | 不随 0.3.0 整批同步；仅当生命周期表确认被 8888/8099 页面消费再取 |
| `engine/scripts/**`、`utils/**`、`siqqis_core/rules/**` 等 | SIQQIS_CORE 11-28 后 W2/W3a/W6/去特化/12-17 治理与性能升级 | **治理工具面漂移** | 不阻塞 0.3.0 生命服务交付；单独立"引擎工具滚动同步"波次，逐批做防私域审计 |

## 3. 对外契约缺口（P0 新发现）

1. **文档/清单落后于代码**：`siqqis.plugin.json` 与 `quickstart.json` 只登记 `growth_projection`，没有 `/api/siqqis/life`（`life_projection`）与 `/api/siqqis/observation`；新能力已由 8099/8888 路由提供但未入册、未对用户可见。
2. **`/api/siqqis/growth` 双端分歧**：SIQQIS_CORE 已判定零消费退役，发行身体页 `ui/body.js` 仍实际调用；同步前必须按 §2 的兼容方案处理，否则整树同步即断 UI。
3. **8888 身体窗口路由面**：`launch.py` 的 `create_app` 只挂 `siqqis_router`（经工作区改动已包含 observation）与 `siqqis_chat_router` + 白名单数据面，未挂 `siqqis_life_router`；`life` 目前只在 8099 生命服务可访问。P2 需按产品意图确认 8888 是否也要暴露 `life`。
4. **观察口径**：`config/siqqis_observation.json` 目前 `audience=community`，SIQQIS_CORE 母仓为 `king`；发行默认应保持 `community`，并确认 `king` 通道在发行环境的数据源可得性。
5. **`social/` 能力仓**：72 文件已入仓但不在 `payload_scope` → 不会随安装 payload 发布；建议保持"仓库保留、默认不发包"，在 CHANGELOG 说明，等共振功能重新启用再纳入并过许可审计。

## 4. 未提交工作区定性处置

工作区 10 个引擎文件改动（mtime 收敛在 2026-12-07~08，测试/自检/纯净度均通过）不是半成品功能，而是 **0.2.0 去 OneTake 化收尾 + 观测投影接入**，全部保留并提交为 P0 基线：

- **去品牌/去 OneTake（保留）**：`engine/king_console/{chat_engine,context_711,server_chat,server_llm,thinking_loop}.py`；`engine/config/port_service_registry.json`（删 8001 OneTake 主服务条目）。
- **观测投影接入（保留）**：新增 `engine/siqqis_core/src/siqqis_core/services/siqqis/observation_projection.py`、`engine/config/siqqis_observation.json`；`body_projection.py` 末尾 `include_router(observation_router)`；`body_projection.py` / `chat_projection.py` 的 manifest upstream 路径修正为 `siqqis_core/src/siqqis_core/...`。
- **设计文档**：`docs/DESKTOP_PET_PLAN.md`（0.3.0 桌宠形态草案，不在 payload）随基线提交，避免丢失；P2 再按需修订/归位。

## 5. 引擎独有（siqqis 有、SIQQIS_CORE 无，8 个）

| 文件 | 定性 | 建议 |
|---|---|---|
| `engine/siqqis_core/static/js/siqqis_poller.js` | 发行旧前端资源（无 SIQQIS_CORE 对应） | 确认无引用后可保留或清理 |
| `engine/config/billing_global_quota.json` | 旧配额配置 | 检查是否入 payload 必要性 |
| `engine/config/hot_update_config.json` | 旧热更新配置 | 同上 |
| `engine/config/resource_limits.yaml` | 旧限流配置 | 同上 |
| `engine/scripts/diag/probe_qoder_custom_models.py` | 旧诊断脚本 | 低风险保留 |
| `engine/scripts/governance/memory_index_budget.py` | SIQQIS_CORE 已改名/迁移后的遗留 | 核对无引用后清理 |
| `engine/scripts/governance/stage_ownership_gate.py` | SIQQIS_CORE 已重构的遗留 | 核对无引用后清理 |
| `engine/services/__init__.py` | 兼容空包标记 | 保留（import 需要） |

## 6. 下一步（P1/P2 输入）

1. **P1 安装防呆加固**：`_validate_target` 加 `resolve()` 防 symlink/junction；补四类拒绝测试；README/quickstart/错误文案写明禁止在发行目录内展开；`scan_purity.py` 加收据/安装产物回潮校验。
2. **P2 能力同步**（按 §2）：先裁决 `/growth` 兼容与 8888 `life` 面；再同步 S1 修复（platform_activity T0、observation/chat envelope、firewall empty_reason、model health、daemon health），发行专属适配（app.py/route/serve）只做增量手术。
3. **P3 版本收口**：版本 0.3.0、quickstart/plugin 能力表补 `life_projection`/`observation`、CHANGELOG/README 同步、全闸（tests + verify_engine + purity + audit_payload + 安装沙箱 smoke）通过后提交。

## 7. 复跑命令

```bash
# 在 F:\siqqis
python -m unittest discover -s tests -q
python scripts/verify_engine.py
python scan_purity.py
git status --short
```
