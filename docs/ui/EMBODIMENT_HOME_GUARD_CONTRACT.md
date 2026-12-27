# 具身桥 · 攻性防壁（防壁）契约（W8 / 0.6.1 交互版 + P0 默认档位/配置隔离/Eggshell 挂载/Detector 巡检 + P1 攻性真挂载/审计）

> 状态：0.6.1 实施基线 · 2026-12-27（P0 + P1）
> 波次：W8（入口/暴露面收口，见 [EMBODIMENT_CAPABILITIES_ROADMAP](EMBODIMENT_CAPABILITIES_ROADMAP.md)）+ 0.6.1 交互控制面补齐。
> 关联：[CORE_RUNTIME.md](../design/CORE_RUNTIME.md) §2.5 · [SINGLE_RELEASE_PACKAGE.md](../design/SINGLE_RELEASE_PACKAGE.md) §7 · [PET_INTERACTION_AUDIT.md](PET_INTERACTION_AUDIT.md)

## 1. 定位与边界

- **命名**：左栏入口 = **防壁**；详情卡片标题 = **攻性防壁**。历史名「家门防壁」作废，不再出现在用户面。
- **产品模型**：单用户本机产品（主人开自家门不是越权）——安全靠「写闸门 + Bearer 令牌 + 短时 confirm token 双闸 + 二次确认条 + 审计日志」，不套多租户威胁模型。
- **完整交互**：只读态势 + 图形化布防图谱（攻性 7 武器节点 + 三瓣枢纽）+ 档位步进（拆除/部署/升档/恢复出厂默认）+ 核级开关（master_off / 清除 signal）+ 单武器开关 + 运行自检（6 项）+ 最近审计动作；每个动作都是真控制，不是只读摘要。
- **默认档位（P0 定调）**：出厂 `arsenal.yaml` 中**攻性 7 项默认全部 OFF**（合规/伦理锁：攻性武器出厂一律关闭）；**边界盾 Eggshell 独立于攻性 7 项，默认 ON 且 `eggshell.yaml` 为 shadow（影子：记录不拦截）**，响应安全头 enforce。面板分组为「边界盾 · Eggshell」+「攻性防壁（7 项）」；攻性档位 `off/std/high` 只看攻性 7 项（`offensive_configured_*`），不把边界盾算成攻性部署。
- **五态口径（configured → implemented → mounted → running → observed）**：每个武器节点同时给出 `configured / implemented / mounted / running / observed / data_quality / freshness`。`effective_enabled = configured ∧ implemented ∧ mounted ∧ running ∧ data_quality=="ok"`；control_plane/observability 由 core 注入真实挂载运行态，Eggshell 由真实 ASGI 中间件挂载，detector 由 core 进程内调度步骤产出，**P1 起 honeytrap / semantic_guard / deception 真实挂载**（关闭时自由路由 404/直通，开启时生效）；仅 `immune_learner` 未挂载（诚实 `implemented`，`deploy_full` 后攻性运行确认 6/7）。
- **P1 攻性真挂载与热切换**：`/api/honey/{free-login,admin/probe,bait}` 始终挂载（关闭 → 404 且零审计；开启 → 假响应并写 `honey_trap_catches.jsonl` + `attack_log.jsonl` 的 `honey_triggered`）；`semantic_guard` 仅对 `/api/honey/*` 诱饵响应注入提示词弹头（需 `honeytrap ∧ semantic_guard`，关闭时无弹头文本/标头）；`deception` 给响应加动态伪装头（`X-Powered-By`/`X-Request-Id`）并对 `/.env`、`/.git/config`、`/wp-login.php`、`/admin`、`/server-status`、`/debug` 返回诱饵页并写 `banner_served`。`teardown` / `master_off.signal` / `SIQQIS_HONEY_TRAPS=off` 热生效无需重启；`SIQQIS_EGGSHELL=off` 只熄边界盾。
- **敲门审计**：`stranger_attempts` 合并统计 `banner_served` + `honey_triggered`（排除 `synthetic:true`），新增 `by_type`、`recent_events`（最近 5 条，含 ts/type/path/method/trap_kind/decoy_kind/severity）、`latest_event_ts`；`control.checks.runtime_mount` 要求 7 个核心挂载面齐备（缺项明示）。
- **诚实外沿**：单包 core 仅监听 `127.0.0.1`，未接 nginx/frpc 时 `external_edge` 为 `unknown`；面板明示「仅服务本机环回；外沿（nginx/frpc）未观测，不宣称公网防护」。
- **已部署 vs 运行确认 vs 顶层档位**：`configured_on/configured_total/configured_posture_level` 含全部 8 槽（含边界盾）；`offensive_configured_on/offensive_configured_total/offensive_configured_posture_level` 仅攻性 7 项（控制台档位与图谱以此为准）；`layers_on/layers_total/posture_level` 为全 8 槽运行确认。出厂态因此 `configured_on=1/8`、`offensive_configured_on=0/7 off`、`posture_level=std`（边界盾运行确认在岗），三组数字各自如实，不混报。
- **配置隔离（P0）**：种子 `engine/config/firewall/arsenal.yaml` 只读，运行期任何 toggle/reset **绝不改写种子**；生效配置 `engine/data/firewall/arsenal.runtime.yaml`（不存在则回落种子）；`reset_defaults` 删除运行期覆盖并清除 `master_off.signal`。
- **诚实边界**：缺 `arsenal` 配置/控制入口不可用/上游不可达时，面板如实降级（不画合成图、不补绿、不显示假 0）；环境变量 `SIQQIS_HONEY_TRAPS=off`（攻性总闸）与 `SIQQIS_EGGSHELL=off`（边界盾闸）优先级高于面板控制，面板只展示不绕过。

## 2. 上游真源

### 2.1 态势（只读）

`GET /api/siqqis/firewall/situation`（schema `siqqis_core.firewall.situation.v1`）：

- 顶层：`verdict`、`summary_cn`、`posture`、`posture_level`（全 8 槽运行确认档位：`off`/`std`/`high`）、`configured_on`、`configured_total`、`configured_posture`、`configured_posture_level`（全 8 槽已部署配置）、`layers_on`、`layers_total`、`live_on`、`boundary`、`offensive_configured_on`、`offensive_configured_total`、`offensive_configured_posture`、`offensive_configured_posture_level`、`offensive_layers_on`、`offensive_layers_total`。
- `boundary`：`{slot:"eggshell", enabled, effective_enabled, state, configured, implemented, mounted, running, observed, data_quality, freshness, note, mode, forms, forms_loaded, forms_status, forms_reason}`；`mode` ∈ `shadow` / `enforce` / `mixed` / `headers_only` / `disabled` / `unknown`（由 `eggshell.yaml` 六形态计算）；`forms` = `input_sanitizer` / `security_headers` / `csrf_guard` / `brute_force_guard` / `request_body_guard` / `ssrf_guard` 的 `{enabled, mode}`。
- `detector`：`verdict` / `reason` / `data_quality` / `freshness{state, age_sec}`；`verdict` 取自 `engine/data/firewall/latest_verdict.json`，新鲜度阈值 `SIQQIS_FIREWALL_DETECTOR_MAX_AGE_S`（默认 7500 秒），超龄/缺文件如实 `unknown`。
- `stranger_attempts`：`honey_triggered` / `honey_triggered_24h` / `synthetic_excluded` / `data_quality` / `window`。
- `emergency_state`：`kill_signal_active` / `env_master_off` / `signal_mtime` / `data_quality`。
- `external_edge`：`status` / `reason`。
- `control`：`{available, reason, auth, confirm_ttl_sec, token_source, recent_actions, checks}`；`token_source` ∈ `env` / `local_file` / `unavailable`；`recent_actions` = `engine/logs/firewall/toggle.log` 最近 10 条（每条 ≤200 字符）；`checks` = 6 项运行自检 `{id,label,ok,detail}`：`arsenal_config` / `eggshell_config` / `eggshell_secret` / `detector_verdict` / `runtime_mount`（要求 eggshell/detector/control_plane/observability/honeytrap/semantic_guard/deception 均挂载，缺项入 detail）/ `control_token`。
- `stranger_attempts`：`{honey_triggered, honey_triggered_24h, synthetic_excluded, data_quality, malformed_lines, invalid_timestamps, window:"sampled_tail_24h", by_type:{banner_served, honey_triggered}, recent_events:[{ts,type,path,method,trap_kind?,decoy_kind?,severity?}], latest_event_ts}`；`honey_triggered` 为 `banner_served` + `honey_triggered` 非合成总数。
- `arsenal`：`{loaded, data_quality, posture, configured_on, configured_total, configured_posture, configured_posture_level, boundary, offensive_configured_on, offensive_configured_total, offensive_configured_posture, offensive_configured_posture_level, offensive_layers_on, offensive_layers_total, layers_on, layers_total, live_on, weapons, deception, skill_counterattack}`；每个类别 `{on, total, items{name:{enabled, effective_enabled, state, configured, implemented, mounted, running, observed, data_quality, freshness, note, impl}}}`。
- `capabilities`：8 槽五态快照；`effective_enabled` 及顶层 `layers_*` 均由五态计算，不补绿。

### 2.2 控制面（写；core 路由）

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/siqqis/firewall/control/status` | 控制入口状态：`{available, reason, auth, confirm_ttl_sec:120, token_source, recent_actions, checks}` |
| `POST` | `/api/siqqis/firewall/control/confirm` | 头部 `Authorization: Bearer <admin token>`；body `{action, ...}`；校验动作 → 返回一次性 `{confirm_token, expires_in:120, action}` |
| `POST` | `/api/siqqis/firewall/control/apply` | 同头部；body `{action, ..., confirm_token}`；校验令牌（存在/未过期/动作完全一致/一次消费）→ 执行 → `{ok, message}` |

动作白名单：

| action | 参数 | 语义 |
|---|---|---|
| `set_weapon` | `weapon`（`eggshell` / `detector` / `honeytrap` / `semantic_guard` / `immune_learner` / `control_plane` / `observability` / `deception`），`enabled`（bool） | 单武器开/关（写运行期覆盖的 `enabled`；退役槽位 422） |
| `deploy` | — | 部署常规项：启用常规 5 项（eggshell/detector/immune_learner/control_plane/observability），跳过带 `require_king_live_auth: true` 的 3 项 → 合计 configured 5/8（攻性 4/7 `std`；出厂边界盾已开时消息为 `enabled 4 slots`） |
| `deploy_full` | — | 升档全员设防：启用含 honeytrap/semantic_guard/deception 在内的全部 8 项 → configured 8/8（攻性 7/7 `high`） |
| `teardown` | — | 拆除全部 8 项（含边界盾）→ configured 0/8、攻性 0/7 `off` |
| `reset_defaults` | — | 恢复出厂默认：删除运行期覆盖、清除 `master_off.signal` → 边界盾影子 ON、攻性 0/7 `off` |
| `master_off` | — | 触发全局熄灯：写 `master_off.signal` 并关闭全部武器 |
| `clear_master_signal` | — | 清除 `master_off.signal`（恢复可部署） |

错误口径：无/错令牌 → 401 `invalid_admin_token`；非法动作/武器 → 422；确认令牌缺失/已消费/过期/动作不一致 → 409；控制入口不可用 → 503；执行失败 → 409 `{ok:false}`。

### 2.2.1 配置隔离与 Eggshell 真挂载 / Detector 巡检（P0）

- **种子 vs 运行期**：`engine/config/firewall/arsenal.yaml` 是只读出厂种子（边界盾 ON/影子 + 攻性 7 项 OFF）；toggle 写 `engine/data/firewall/arsenal.runtime.yaml`（原子替换）；读取优先级 runtime → seed；`reset_defaults` 移除 runtime。`paths.py` 为唯一路径出口（`seed_arsenal_path` / `runtime_arsenal_path` / `effective_arsenal_path`）。
- **Eggshell 挂载**：`siqqis_core/firewall/mount.py::mount_core_firewall(app)` 在 `serve.py` 应用装配时挂载动态子类 `CoreEggshellMiddleware`，每次请求以 `arsenal_toggle.is_enabled("eggshell")` 门控（关则直通）；CSRF 密钥来自 `EGGSHELL_CSRF_SECRET` 或自动生成 0600 `engine/data/runtime/eggshell_csrf_secret`；`eggshell.yaml` 六形态默认 `input_sanitizer/csrf_guard/brute_force_guard/request_body_guard/ssrf_guard=shadow`、`security_headers=enforce`，`csrf_guard.exempt_paths` 含 `/api/`、`/healthz` 以免拦本机 JSON API。环境变量 `SIQQIS_EGGSHELL=off` 为边界盾总闸。
- **Detector 巡检**：`core_scheduler` 每周期执行 `engine/scripts/firewall/detector.py --scan --json`，写 `engine/data/firewall/{latest_verdict.json,attack_log.jsonl}`，并在调度状态记 `last_run.firewall_detector`；失败只记 `error/rc` 不杀调度。
- **P1 攻性挂载细节**：`mount.py` 先 `include_router(honey_trap_endpoint.build_router())`（始终，关闭由端点返回 404），再依次 `add_middleware(PromptBombFooterMiddleware)` → `CoreDeceptionMiddleware(root=...)` → `CoreEggshellMiddleware`（最后加入=最外层）。`firewall/deception.py` 不依赖 `human_review`；`honey_trap_endpoint` 在 `semantic_guard` 关闭时不嵌入弹药，`prompt_bomb_middleware` 需 `semantic_guard ∧ honeytrap` 均开才加标头。审计写路径可由 `SIQQIS_FIREWALL_ATTACK_LOG` / `SIQQIS_FIREWALL_CATCH_LOG` / `SIQQIS_FIREWALL_ADVERSARY_DIR` 覆盖（测试沙箱）。

### 2.3 管理员令牌来源（单用户本机产品）

`firewall_router.ensure_admin_token(root)`：

1. 环境变量 `SIQQIS_FIREWALL_ADMIN_TOKEN` 非空 → 优先使用，`token_source=env`；
2. 否则读 `<core_home>/engine/data/runtime/firewall_admin_token`（不在则首次**按需生成** 0600 文件），`token_source=local_file`；
3. 文件不可写/不可读 → `available=false`，`reason="admin_token_unavailable:<ErrType>"`。

桌宠 `embodiment_bridge.controlFirewall()` 读取同一来源（env 优先，其次 `<coreHome>/engine/data/runtime/firewall_admin_token`），因此安装后默认即可控，无需手工配置；仍保持 Bearer + confirm token 双闸，桌面操作不绕过审计。

## 3. 冻结响应 `siqqis.pet.home_guard.v1`

`GET /api/pet/home-guard`（只读）：

```json
{
  "ok": true,
  "schema": "siqqis.pet.home_guard.v1",
  "state": "connected",
  "reason": null,
  "base_url": "http://127.0.0.1:8899",
  "verdict": "quiet",
  "summary": "攻性防壁 · 安静",
  "posture_level": "std",
  "configured_on": 5,
  "configured_total": 8,
  "configured_posture": "partial",
  "configured_posture_level": "std",
  "layers_on": 2,
  "layers_total": 8,
  "live_on": 2,
  "honey_triggered_24h": 3,
  "data_quality": "ok",
  "detector": { "verdict": "quiet", "reason": null, "data_quality": "ok", "freshness": { "state": "fresh", "age_sec": 12 } },
  "stranger": { "honey_triggered": 3, "honey_triggered_24h": 3, "synthetic_excluded": 1, "data_quality": "ok", "window": "sampled_tail_24h", "by_type": { "banner_served": 1, "honey_triggered": 2 }, "recent_events": [{ "ts": "2026-12-27T00:00:00Z", "type": "honey_triggered", "path": "/api/honey/free-login", "method": "POST", "trap_kind": "invisible_button_free_login", "severity": "high" }], "latest_event_ts": "2026-12-27T00:00:00Z" },
  "emergency": { "kill_signal_active": false, "env_master_off": false, "signal_mtime": null, "data_quality": "ok" },
  "control": { "available": true, "reason": null, "auth": "bearer_local_token+short_lived_confirm_token", "confirm_ttl_sec": 120, "token_source": "local_file", "recent_actions": ["2026-12-27T… DEPLOY weapons.eggshell source=api"], "checks": [{ "id": "arsenal_config", "label": "布防配置", "ok": true, "detail": "arsenal.yaml" }] },
  "boundary": { "slot": "eggshell", "enabled": true, "effective_enabled": true, "state": "running", "mode": "shadow", "forms": { "input_sanitizer": { "enabled": true, "mode": "shadow" } }, "forms_loaded": true, "forms_status": "ok" },
  "offensive_configured_on": 0, "offensive_configured_total": 7, "offensive_configured_posture_level": "off",
  "arsenal": {
    "loaded": true, "data_quality": "ok", "posture": "partial",
    "configured_on": 5, "configured_total": 8, "configured_posture": "partial", "configured_posture_level": "std",
    "boundary": { "slot": "eggshell", "enabled": true, "effective_enabled": true }, "offensive_configured_on": 4, "offensive_configured_total": 7, "offensive_configured_posture_level": "std",
    "layers_on": 2, "layers_total": 8, "live_on": 2,
    "weapons": { "on": 2, "total": 7, "items": { "eggshell": { "enabled": true, "effective_enabled": true, "state": "running", "configured": true, "implemented": true, "mounted": true, "running": true, "observed": false, "data_quality": "ok", "freshness": { "state": "unknown", "age_sec": null }, "note": "…", "impl": "…" } } },
    "deception": { "on": 1, "total": 1, "items": {} },
    "skill_counterattack": { "on": 0, "total": 0, "items": {} }
  },
  "external_edge": { "status": "quiet", "reason": null }
}
```

- 只透传白名单字段（`slots`/未知字段不下发）；缺测字段为 `null`，**不补 0**；缺 `schema`/非对象 → `unavailable + bad_payload`。
- 失败/关闭形态：`{ok:false, schema, state:"unavailable"|"disabled", reason, base_url, 其余全 null}`；错误 `reason` 同 W1–W7 口径。

## 4. 控制写面（桌宠本机）

| 路由 | 说明 |
|---|---|
| `POST /api/pet/firewall/control` | 写闸门（同源 + JSON + `x-pet-token`）→ `embodiment_bridge.controlFirewall(body, {coreHome})`：取令牌 → `POST /confirm` → 取一次性 `confirm_token` → `POST /apply` → 返回 `{ok, schema:"siqqis.pet.firewall_control.v1", state, reason, action, message}`；成功 200，关闭态 409，其余失败 400 |

聚合快照 `GET /api/pet/embodiment` 的 `capabilities` 仍为 5 项：`inbox` / `situation` / `todos` / `growth` / `home_guard`（`{available, reason, verdict, summary}`）。

## 5. 呈现与交互（`apps/pet/public/index.html`）

- **左栏 rail**：四组排序 — 日常（待办 / 邮件 / 对话）· 守护（**防壁** / 成长）· 本地资产（项目 / 知识）· 外观与创作（形象 / 工坊 / 主题 / 声音）+ 底部锁定/隐宠；模型设置内嵌对话，记忆/知识合并为「知识」面板；托盘菜单同名「攻性防壁（防壁态势 · 部署与交互）」。
- **面板 `#homeguard-panel`（标题「攻性防壁」）**：静态结构 `头部（含 #homeguard-state-chip + #homeguard-verdict 态势芯片） + #homeguard-status + #homeguard-confirm（二次确认条） + #homeguard-body`；不设冗余「结论」卡，主体渲染四块：
  0. **边界盾 · Eggshell**（P0 分组，先于攻性图谱）：模式 chip（影子/拦截/混合/已关闭）+ 挂载/运行 chip + 六形态 chip（输入清洗/安全头/CSRF/暴力破解/请求体/SSRF）+ 说明 + 单键「开启边界盾（影子）/关闭边界盾」（仍走二次确认条）；`boundary` 缺失时诚实显示未知。
  1. **攻性防壁布防图谱**：SVG 星形（中心 `攻性防壁 x/y 已部署` + 运行确认行；兵器顶部横排 7 个攻性武器节点——不含边界盾；左下技能反制 + 右下伪装枢纽）；节点按 configured `enabled` 显示已部署/关闭，运行确认另用 ◐/● 区分；点击节点=开/关该武器（只弹二次确认条，不直接发请求）；悬停 title 含状态与 note；图谱下方 `<details>`「武器五态明细（8 项 · 部署/实现/挂载/运行/观测）」逐项列五态布尔 + 原始 `state`/`data_quality`；`arsenal.loaded !== true` 时显示「布防配置不可用（…）。不展示合成布防图。」。
  2. **攻性防壁控制台**：当前档位 chip（按 `offensive_configured_posture_level`：`当前：关闭/部署/升档 · 攻性已部署 x / 7 · 运行确认 a / b`）+ master_off chip；档位步进器 3 键（拆除→`teardown` / 部署→`deploy` / 升档→`deploy_full`，当前档 disabled+高亮）+「恢复出厂默认」按钮（`reset_defaults`）；核级开关（触发 `master_off` / 清除 signal，仅 `kill_signal_active` 时可清除）；控制入口可用性 + 令牌来源 + confirm TTL 提示 + 「部署以 arsenal 配置为准、运行确认由挂载证据决定」说明；控制不可用时全部写按钮禁用且明示原因。
  3. **敲门记录**：近 24 小时触发、真实蜜罐命中、来源分布（诱饵响应 / 瓮城触陷）、已排除合成演练、数据质量、探测器（verdict/原因/新鲜度）；有 `recent_events` 时追加 `<details>`「最近敲门明细（n 条）」。
  4. **应急与边界**：紧急关闭信号 / 环境总闸关闭 / 控制入口（可用（令牌来源） 或 未开放（中文原因））/ 外沿状态。
  5. **运行自检与最近审计（P0/P1，位于控制台下方）**：`运行自检 n / m 通过` +「重新自检」按钮 + 6 项自检芯片（配置/边界配置/边界密钥/探测器判决/运行挂载/控制令牌）；`<details>` 展开 `recent_actions` 最近 10 条 toggle 审计；P1 增 `<details>`「最近敲门审计（n 条）」来自 `stranger.recent_events`；边界盾描述与控制台说明写明「仅服务本机环回 127.0.0.1；外沿（nginx/frpc）未观测，不宣称公网防护」。
- **二次确认条**：任何动作先写 `homeguardPending` → 展示「将要执行：… —— … 确认后立即执行并写入审计记录。」→ 「确认执行」发 `POST /api/pet/firewall/control`；「取消」/Esc 清空 pending 且不发请求；执行中禁用按钮；成功后 `refreshHomeguard()` 重拉态势并刷新图谱；失败显示中文原因且不补绿。
- **诚实降级**：不可达写「未连上硅炁（reason）。防壁态势未知，不做估算。」；关闭写「具身模式已关闭（PET_EMBODIMENT=off）。防壁态势未知。」；未知态下档位全禁用、不画图谱。
- **视觉可读性（0.6.1 补丁）**：三主题定义 `--surface-solid`，卡片/内层 `.mind-block`/档位按钮/确认条/芯片全部实色（computed alpha=1），不再透出宠物背景；布防图底板固定深色高对比（`#0b1120`），武器节点顶部横排（间距 77 单位）+ 伪装/技能反制左右下枢纽，8 标签 14px、无重叠、不越界；图谱标题只保留 mind-block 一层；当前档位按钮禁用态保持可见（opacity 1）；`file_missing` 等探测器原因中文化。
- **归属**：`#homeguard-panel` 纳入点击穿透交互区、Esc（先取消 pending 再关面板）、外点保持、`closeOtherPanels` 互斥；`window.siqqisPet.openHomeGuard()`。

## 6. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 核心控制面单测 | `python -m unittest tests.test_firewall_control -q`（含在 `npm run test:core`） | 本地 token 自动生成 0600 / env 覆盖 / status / 401 / 422 / confirm→apply 全动作（set_weapon、deploy、deploy_full、teardown、master_off、clear_master_signal、reset_defaults）/ 409 失配·过期·复用 / **configured 0→5(std)→8(high)→0(off)、deploy 常规 5 项与 deploy_full 3 项分流** / 隔离 root |
| P0/P1 运行期与挂载单测 | `python -m unittest tests.test_firewall_runtime -q`（8 项） | P0：seed 边界影子开/攻性全关；deploy→deploy_full→reset_defaults 写覆盖且 seed 不变；Eggshell 挂载/门控/enforce；detector 调度。P1：三武器挂载且关闭 404/零审计；开启后 `/api/honey/free-login`+`admin/probe`+`bait` 假响应/弹头标头、`/.env` 诱饵页与伪装头；统一审计计数/`by_type`/`recent_events`；semantic 门控；`master_off.signal`/`SIQQIS_HONEY_TRAPS=off`/teardown 热立即生效；重启持久化 |
| 桥契约单测 | `node --test test/embodiment_home_guard.test.js` | getHomeGuard 归一（含 configured 字段与白名单裁剪）/ 缺测 null / quiet / bad_payload / http_500 / disabled 零请求 / snapshot 无 mind·evolution / controlFirewall env·本地文件·缺令牌·校验·关闭·失败 |
| 真机具身门 | `npm run test:home-guard` | Electron mock（24 PASS）：防壁改名、四块齐（无结论卡）+ 头部态势芯片、边界盾分组/六形态/五态明细 8 行、自检 6/6 + 审计日志、控制不可用禁用、quiet 7 攻性节点图谱、节点点击→确认条→confirm→apply（Bearer+ct）→刷新节点、档位取消不发请求、teardown→刷新、**部署→控制台切「部署」4/7 std→升档切「升档」7/7 high→恢复出厂 0/7 off 边界影子开**、视觉可读性（三主题实色/深色图谱/无重叠标签）、不可达/关闭零请求 |
| 面板生命周期门 | `npm run test:panels` | 写闸门 403 未触达 core；项目登记/移除；记忆编辑/删除；知识节点详情/邻居跳转 |
| 回归 | `npm run verify` + `npm run test:ui` | 路由/DOM 入册 + catch-all 顺序 + 负向回潮守卫（旧 rail/panel 出现即红）+ B5d 防壁面板开合 |

## 7. 回滚与不做

- `PET_EMBODIMENT=off` → 全部具身端点 `disabled` 零请求；面板隐藏；1.0 六入口不变。控制面为独立路由，不启用具身面时不暴露桌宠写面（core 控制面仍仅回环 + 令牌双闸）。
- 不做跨机/多租户；不做任意 YAML 编辑；不做退役武器启用；不绕过 `SIQQIS_HONEY_TRAPS=off` / `SIQQIS_EGGSHELL=off`；不在桌面直接写 arsenal 文件（只经 `arsenal_toggle` 审计路径，且只写运行期覆盖、不改种子）。
