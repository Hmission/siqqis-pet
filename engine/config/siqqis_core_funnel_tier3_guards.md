# SIQQIS_CORE 漏斗记忆 Tier 3 — 专项护栏（按工具类型触发）

> **加载方式**: gate-guard hook 在检测到特定工具类型时注入对应规则  
> **所属**: AGENTS.md 漏斗分层 · Tier 3（底层，特定触发）  
> **上层**: `config/siqqis_core_funnel_tier2_exec.md`（Tier 2）

---

## 静态资源预压缩（Edit JS/CSS 触发）

- **铁律**: Edit JS/CSS → 下一条 tool_call 必须 `cd human_review/web_ui && npm run build`（JS/TS）或 precompress（仅CSS）。严禁手动复制 canvas-* 到 static 目录
- **硬拦截**: pre-commit hook 自动压缩 + mtime 终验。逃生口: `SIQQIS_SKIP_PRECOMPRESS=1`
- **SSOT**: `docs/platform/STATIC_ASSET_PRECOMPRESS_GOVERNANCE_SSOT.md`

## Git 纪律（Bash git 命令触发）

- **铁律**: 禁止 `git add .` / `-A` / `--all` / `-- <path>` / `commit -a`。推荐 `python scripts/governance/safe_commit.py`
- **校验**: commit 前 `git diff --cached --name-only` 须精确匹配。逃生口: `SIQQIS_ALLOW_RAW_GIT_ADD=1`
- **SSOT**: `git-stage-isolation` skill | `.cursor/rules/git-governance.mdc`

## Nginx 纪律（Bash nginx 命令触发）

- 唯一合法: `nginx -s reload` / `nginx -t`。禁止 stop/kill/hard-restart。逃生口: `SIQQIS_ALLOW_NGINX_RESTART=1`
- **SSOT**: `.cursor/rules/nginx-restart-discipline.mdc`

## 搜索与子Agent深度控制（Task/SearchCodebase 触发）

- **铁律**: 子Agent禁止创建孙Agent（深度≤1）| 每轮并行搜索≤5 | 连续搜索≤8轮 | KG优先级 > 搜索
- **三维管控 (v3)**: 广度(≤5并行/轮) × 深度(≤8连续轮) × 合规(KG旁路检测)
- **硬阻断**: `.qoder/hooks/search-depth-guard.py`
- **SSOT**: `.cursor/rules/screenshot-text-model-guard.mdc`

## 指南针系统（所有工具）

- **铁律**: 三字段（定位/导航/深入）+ 五秒测试 | 钩子必须用 `scripts/hooks/compass.py` 共享库
- **SSOT**: `docs/platform/COMPASS_SYSTEM_SSOT.md`

## 前端源码目录写入防护（Write/Edit 触发）

- **源码 SSOT**: `editing_center/src/` | 构建输出: `editing_center/static/js/`
- **禁止**: `human_review/web_ui/static/js/` 下新建 JS | 手动复制构建产物
- **SSOT**: `docs/platform/FRONTEND_SOURCE_MIGRATION_PLAN.md`

## NSSM 路径纪律（Bash nssm 触发）

- Python: `from scripts.ops.nssm_path import get_nssm, run_nssm`，禁止裸调 `"nssm"`
- PS: `$nssm = Join-Path $PSScriptRoot 'nssm.exe'`
- **SSOT**: `docs/ops/NSSM_PATH_SSOT.md`

## 漂移防御细则（承接 AGENTS.md §7 下沉 · 2026-09-28）

- 锚点 TTL 5 分钟，过期重新 gate；同轮超 8 次工具调用强制重新 gate
- 身份回锚=重读 AGENTS.md §1；漂移信号四类：忘身份 / 跳门禁 / 连续搜索不生产 / 偏离 north_star
- 逃生变量（`SIQQIS_SKIP_NSSM_GUARD`、删 tracker、跳门禁等）**仅限 hook/门禁自身 bug 时使用**；严禁因嫌麻烦绕过正常运行中的 hook
- Hook 顺从三步：①读拦截理由理解保护盲区 ②按指引修正 ③抱怨/找逃生=漂移信号→gate 回锚

## NSSM 详案（承接 AGENTS.md §8 下沉 · ADR-0226 全链）

- 三级工具：读=`nssm_reg.py`（注册表直读零 nssm.exe）/ 写=`nssm_path.py:run_nssm()`（CREATE_NO_WINDOW+UTF-16LE 解码）/ 配=`nssm_config_apply.py`
- 防护层：`nssm-guard.py`（PreToolUse 硬拦截）+ `nssm_popup_killer.py`（弹窗自关）+ `nssm_reg.py`（SCM API）
- 审计: `logs/nssm_audit_*.jsonl` · `logs/nssm_guard_audit.jsonl`
- PS1 治理（Wave1✅→Wave4）: 全部 `Invoke-NssmReg` 桥接；`nssm install/continue` 无 Python 等价物保留 `$NssmExe`（L2 自愈护）；pre-commit `scripts/ops/detect_bare_nssm.ps1` 拦截
- 模板: `.qoder/plans/nssm-ps1-full-governance-plan.md` | 详案: `.qoder/plans/nssm-0xc0000142-prevention-plan.md`
