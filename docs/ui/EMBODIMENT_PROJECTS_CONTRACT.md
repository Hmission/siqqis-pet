# 项目 · 连仓面板契约（EMBODIMENT_PROJECTS_CONTRACT）

> 状态：0.5.0 下一波 W3-a 实施基线 · 2026-12-26
> 适用：单发行包（桌宠壳 + 内嵌硅炁核心）
> 关联：[SINGLE_RELEASE_PACKAGE.md](../design/SINGLE_RELEASE_PACKAGE.md) §7 · [CORE_RUNTIME.md](../design/CORE_RUNTIME.md) §2.2 · [install.md](../../install.md) §05

## 1. 目标与边界

- 让桌宠看见「母仓 + 已登记肢体仓」的身份、路径、git 状态与最近脉动时间；把连仓从一次性的 CLI 登记变成可见、可刷新、有周期巡逻的产品面。
- **只读肢体仓**：只读 git 元数据（head/branch/提交数/已跟踪文件脏数），不读写项目文件内容、不执行项目脚本、不代修子仓（ADR-0297 §2.5 边界）。登记仍由 `engine/scripts/governance/repo_link.py` 完成。
- **读侧不现采**：`GET /api/siqqis/subrepos` 只拼装注册表 + 最近一次 `repo_pulse.json`；现采只发生在 `POST /api/siqqis/subrepos/pulse`（桌宠侧经本机写闸门）或调度周期里。避免面板轮询把 8899 变成 git 执行器。
- **诚实缺省**：缺注册表 / 缺快照 / 快照过期 / 仓未入最新脉动 / 目录不可达 / 非 git 仓 → 逐项指名原因，不补绿、不报合成 0。

## 2. 核心路由（siqqis-core 剖面，34 条）

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/siqqis/subrepos` | 读注册表 + `engine/data/runtime/repo_pulse.json` → `siqqis.subrepos.v1` 视图 |
| `POST` | `/api/siqqis/subrepos/pulse` | 现采：运行 `engine/scripts/governance/repo_pulse.py --json`（只读探测）→ 返回同一视图 + `pulse_ran/pulse_rc/pulse_error`；失败返回 502 且 `pulse_ran=false`（不补绿） |
| `POST` | `/api/siqqis/subrepos/register` | 登记肢体仓：`repo_link.add_repo(REGISTRY, path, repo_id/name/kind/tier, root=ENGINE.parent)` → 同一视图 + `added/created_mother`；缺路径 400 `path_required`；`RepoLinkError` 400 `{ok:false,code,error}`（`path_not_found`/`path_is_mother`/`id_exists`/`path_exists`/`kind_invalid`/`tier_invalid`/`id_invalid`） |
| `POST` | `/api/siqqis/subrepos/remove` | 解除肢体登记：`repo_link.remove_repo(REGISTRY, id)` → 同一视图 + `removed`；缺 id 400 `id_required`；母仓 400 `cannot_remove_mother`；未找到 400 `id_not_found` |

### 2.1 `siqqis.subrepos.v1` 视图字段

| 字段 | 说明 |
|---|---|
| `ok` | 路由本身成功（视图可读）；不代表每个仓健康 |
| `schema` | `"siqqis.subrepos.v1"` |
| `registry_ok` / `registry_error` | 注册表（`engine/config/repo_registry.json`）是否可读 |
| `mother_repo_id` | 注册表 `authority.mother_repo_id` |
| `pulse` | `{available, probed_at, age_seconds, stale, stale_after_s, summary, error}`；`stale_after_s` 默认 21600（6h，可由 `SIQQIS_REPO_PULSE_STALE_S` 覆盖，最小 60） |
| `pulse_summary` | 最近一次脉动 `summary` 原样透传（`total/limbs/mothers/ok/dirty/not_git/unreachable/empty_repo`） |
| `repos[]` | 注册表条目 + 脉动字段：`id,name,path,role,kind,tier,lifecycle,linked_at,vcs` + `pulse_state, pulse_error, reachable, is_git, head, branch, head_date, git_commits, dirty_count` |
| `counts` | `{total, limbs, ok, dirty, unreachable, unpulsed}`（按视图口径现算） |

`pulse_state` 取值：`ok` / `unreachable` / `not_git` / `empty_repo` / `invalid` / `unpulsed`（有快照但该仓未在其中）/ `no_pulse`（尚无快照）。

### 2.2 脉动快照 `siqqis.repo_pulse.v1`（`engine/data/runtime/repo_pulse.json`）

```json
{
  "schema": "siqqis.repo_pulse.v1",
  "probed_at": "2026-12-26T06:00:00Z",
  "duration_ms": 42,
  "registry": "F:/SiqqisPet/engine/config/repo_registry.json",
  "registry_ok": true,
  "registry_error": null,
  "mother_repo_id": "siqqis_core-mother",
  "summary": {"total": 2, "limbs": 1, "mothers": 1, "ok": 2, "dirty": 0, "not_git": 0, "unreachable": 0, "empty_repo": 0},
  "repos": [{"id": "proj-a", "role": "limb", "state": "ok", "head": "abc1234", "branch": "main", "head_date": "...", "git_commits": 12, "dirty_count": 0, "path": "D:/work/proj-a"}]
}
```

- 落盘：原子替换；由 `core_scheduler` 每周期调用（`entry.repo_pulse` 记 `rc/probed_at/summary`，`executed` 含 `PATROL:repo_pulse (连仓脉动)`）。
- 手动：`python engine/scripts/governance/repo_pulse.py --json`；`--registry/--out` 可指自定义路径（退出码 2 = 注册表缺失/损坏）。
- **不改写注册表**（与早先 dev 版 `probe_repo_registry.py` 不同：产品态注册表是用户仓清单，脉动快照独立落数据根，避免每次脉动把 tracked 配置写脏）。

## 3. 桌宠本机面

| 路由 | 说明 |
|---|---|
| `GET /api/pet/projects` | 经 `embodiment_bridge.getProjects()` 读 core `/api/siqqis/subrepos`，归一为 `siqqis.pet.projects.v1`（失败/关闭态诚实 `unavailable/disabled` + `reason`，`repos:[]`、`pulse:null`、`counts:null`） |
| `POST /api/pet/projects/pulse` | 写闸门（同源 + JSON + `x-pet-token`）→ `embodiment_bridge.pulseProjects()` → core `POST /api/siqqis/subrepos/pulse`（前端等待上限 ≥75s） |
| `POST /api/pet/projects/add` | 写闸门 → `embodiment_bridge.registerProject()` → core `POST /api/siqqis/subrepos/register`；失败透传 `code/error/reason`（不补绿） |
| `POST /api/pet/projects/remove` | 写闸门 → `embodiment_bridge.removeProject(id)` → core `POST /api/siqqis/subrepos/remove`；空 id 直接失败 `id_required`；母仓拒绝原样显示 |

UI：左栏「项目」→ `#projects-panel`：
- 头部状态芯片（已连接/未连接/具身模式已关闭）；状态行显示快照时刻/距今秒数/`已过期` 或缺失原因；
- 每仓一行：母仓/肢体徽标 + 名称 + 脉动状态徽标 + `kind · tier · head · 分支 · 未提交改动/工作区干净 · 提交数` + 路径；
- 登记表单（0.6.1）：路径（必填）+ id/显示名（可选）+ kind/tier 下拉 + 「登记」按钮（写闸门）→ 成功后清空表单、自动触发一次脉动并刷新列表；失败显示中文 `code/error`（如重复 id「登记失败：id 已存在: …」）；路径输入框支持 Enter 提交；
- 每行肢体（非母仓）带「移除」按钮：**两次点击确认**（首次→「再点确认移除」，5 秒未确认自动复位，期间不发请求；再次点击→ `POST /api/pet/projects/remove` → 成功后自动脉动刷新）；母仓不显示移除按钮；
- 空态：显示「可在上方表单直接登记…」+ `repo_link.py add` CLI 指引；
- 「刷新脉动」按钮（写闸门）→ 触发现采并重绘；打开期间随具身轮询自动刷新（`!projectsBusy` 防重入）。

## 4. 验收门

- 核心：`tests/test_core_profile.py`（34 路由精确集合）、`tests/test_repo_pulse.py`（真 git 探测：ok/dirty/not_git/empty_repo/unreachable + 调度接线 + register/remove 路由成功/错误/母仓拒绝）、`product_invariants_probe.routes_subset`、`siqqis_release_preflight.route_surface`。
- 桌宠：`test/embodiment_bridge.test.js`（getProjects/pulseProjects/registerProject/removeProject 连通/错误码/关闭态）、`npm run test:panels`（Electron：写闸门 403 + 表单登记 + 重复 id 错误 + 两次点击移除 + 自动脉动）、`scripts/verify.mjs`（rail/panel/路由顺序/接线静态门）、`node scripts/lint_frontend.mjs`、`test/ui_layout.check.mjs`（B5b）。
- 实机：`GET /api/siqqis/subrepos` 200 schema 正确；`POST /api/siqqis/subrepos/pulse` 触发脚本并落 `repo_pulse.json`；桌宠 `/api/pet/projects` 透传；调度周期 `entry.repo_pulse.rc=0`。

## 5. 不做

- 不改写/自动接入肢体仓的 hooks、脚本或依赖（只登记 + 只读探测）。
- 不做跨仓聚合评分（肢体健康不进产品硬不变量/评分）。
- 移除只删注册表条目，不删除肢体仓文件、不撤销肢体仓内用户自行安装的 hook；母仓不可移除；不改写注册表之外的仓配置。
- 面板登记/移除与 `repo_link.py` 共用同一 `repo_link` 实现与同一注册表真源（不另造旁路）。
