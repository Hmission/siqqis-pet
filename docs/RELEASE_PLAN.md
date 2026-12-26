# 发行方案 · 0.2.0

> **历史文档（已被 0.5.0 单发行包取代）**：本文件记录 0.2.0 时期的发行方案，端口/安装形态/能力口径已过时（如 8099 生命服务、IDE 扩展目录安装）。当前安装与连仓见 [install.md](../install.md) 与 [docs/design/SINGLE_RELEASE_PACKAGE.md](design/SINGLE_RELEASE_PACKAGE.md)。

> 状态：**可发行** · 目标版本：0.2.0 · 基线：`main @ 78879cf`（OneTake 残留已剔除）
> 依据：2026-12-07 仓内只读复查（版本 / 产物 / 打包 / 载荷 / 纯净度 / 宿主 / CI）
> 判定：五项阻塞已打穿；**本地可发行**（宿主注册/开机自启仍按诚实标注 unverified）
> 进度：W1-W5 ✅ 全闭环；post-release 去 OneTake 化 ✅（78879cf + tag v0.2.0 重打 + 正式包重出）

## 0. 决策摘要

| 项 | 决定 |
|---|---|
| 版本号 | **0.2.0**（minor）。Unreleased 是成组新能力（引擎后端、安装器、3D 具身页、文档系统），按 SemVer 记 minor；不建议 0.1.1 |
| 发行物 | `dist/siqqis-0.2.0.zip` + `.sha256` + 文件清单 JSON + `CHANGELOG [0.2.0]` + 本地 tag `v0.2.0` |
| 发行范围 | 本地发行（仓内无远端）；远端就绪后再补 CI 与推送 |
| 历史资产 | `dist/siqqis-0.1.0.zip`（22 项骨架包）保持不动，不作为 0.2.0 产物 |
| 流程文档 | 本文件位于 `docs/`，不进入安装 payload（payload 只含 `docs/design`） |

## 1. 基线事实（可重跑）

| 项 | 事实 |
|---|---|
| 版本 | `.version` 与 manifest 均为 0.1.0；HEAD 距 tag 14 个提交 |
| 0.1.0 产物 | `dist/siqqis-0.1.0.zip`：22 项、14,759 B、2026-11-24 23:52:11、sha256 `0087dc0b…f0401f23`；与当前树多个文件不一致 |
| 安装器 | dry-run 1718 文件 / 32,281,609 B；`tests/test_install.py` 4 项通过；升级保留 engine/data |
| 打包器 | `scripts/release.py` 全工作树 rglob 打包；不校验版本一致性、不跑测试；sha256 只打印不落盘 |
| 载荷 | 安装器 1718 文件中含 `engine/.qoder`、`engine/.cursor` 私域文件与 `engine/data` 运行态文件；`release.py` 还会带上 `engine/logs`、`engine/_hot_data`；另有 `engine/deploy/siqqis-plugin` 16 文件旧插件副本被 git 跟踪、与根目录全部 DIFF |
| 纯净度 | 默认用户面档通过；`--include-engine` 发布档 130+ 项失败（含误报，需按 staging 重做） |
| 宿主 | qoder / cursor 仅 payload 安装，扩展注册 `unverified`；开机自启、首次模型向导 `not_implemented` |
| 通道 | 无远端；`.github` 无 workflows；工作树脏（1 改 + 4 未跟踪图片） |

## 2. 五项阻塞与打穿方案

### B1（P0）载荷私域剥离

**现状**：安装器与打包器按工作树扫描，会把未跟踪的私域上下文与运行态数据带进产物。

**改动**
1. 新增 `scripts/payload_scope.py`，作为载荷唯一清单（install / release 共用同一份）。
2. 目录级排除：`.git`、`.qoder`、`.cursor`、`logs`、`_hot_data`、`__pycache__`、`.pytest_cache`、`node_modules`、`.venv`，以及 **`engine/deploy/siqqis-plugin`**（已被 git 跟踪的 16 文件旧插件副本，manifest / install / launch / quickstart / README 与根目录全部 DIFF；不剔除会双份插件入包）。
3. `engine/data` 改为**白名单**（deny-by-default）：先由 `engine/data` 现有文件反推出「引擎启动必需公共种子」正向清单（如 `cip_baseline.json`、`dna_registry.json` 等，随 W1 盘点落盘），只放行清单内条目；`agent_inbox`、`.locks`、`*usage*.jsonl`、`thinking_breadcrumbs.jsonl`、`pid_registry.*`、`session_runtime`、含内部代号的导出目录一律不随包。
4. `.env*.example` 先脱敏再决定是否随包；未脱敏不入包。
5. 新增 `scripts/audit_payload.py`：对 staging 做私域路径 / 内部代号 / 密钥标记三重扫描，命中即失败。

**验收**
- `install.py --dry-run` 清单零命中上述私域路径；
- staging 产物经纯净度默认档 + `audit_payload.py` 全绿；
- 测试全绿，`scripts/verify_engine.py` 通过；
- fresh / upgrade 安装 smoke 通过（升级保留运行数据）。

### B2 打包器 v2（`scripts/release.py`）

**改动**
1. 前置校验：`manifest.version == .version == CHANGELOG 顶部版本`。
2. 构建源改为 `git ls-files` + `payload_scope` 白名单（只打跟踪文件，不再 rglob 工作树），并叠加 B1 排除表（含 `engine/deploy/siqqis-plugin` 旧副本）：先 `git ls-files` → 再过排除表 → 再对 staging 自检。
3. 默认跑测试（`python -m unittest discover -s tests -q`），失败即拒包。
4. 产物三件套：zip（条目排序、固定时间戳、可复现）+ `.sha256` + 文件清单 JSON（路径/字节/hash）。
5. 构建后自检：条目 ⊆ 白名单、数量与 staging 一致、sha256 可复核。
6. `--skip-tests` / `--allow-dirty` 只用于本地调试，出包禁用。

**验收**
- 两次构建 sha256 一致（可复现）；
- 产物内零私域路径；清单可逐条复核；
- 断网 / 无远端环境下可完成出包。

### B3 版本结算

1. `python scripts/bump-version.py 0.2.0`（同步 `.version` + manifest）。
2. CHANGELOG：`Unreleased` 结算为 `[0.2.0] - 出包日`。
3. README 首行版本标识更新为 0.2.0。
4. 出包并验收通过后打 annotated tag：`v0.2.0`。

**验收**：`.version` / manifest / README / CHANGELOG / tag 五处一致。

### B4 宿主真机验证

1. Qoder：`python install.py --host qoder` → `~/.qoder/extensions/siqqis/launch.py` → 页面 8888 → 聊天 → 关闭窗口后生命服务 8099 存活。
2. Cursor：同流程。
3. 确认宿主是否自动加载扩展（当前未实现注册 API）；结论回写 `docs/design/INSTALL_MATRIX.md`。
4. 未通过前，文档继续标 `unverified` / `not_implemented`，不得对外宣称自动加载。
5. P1：清洁机无宿主 8099 验收（当前 `not_verified`）。

### B5 CI / 发布闸 + 工作树清理

1. 新增 `scripts/release_check.py` 一键闸：版本一致 → 测试 → 纯净度 → 载荷审计 → 工作树 clean → 构建自检；任一失败退出非零。纯净度闸需先修误报规则（`.env*.example` 不判 FAIL），否则发布档天天红、失去门禁意义。
2. 远端就绪后新增 `.github/workflows/release-check.yml`（push / PR 跑同一套检查）。
3. 工作树清理：图片 **5 张全部保留并提交**（大王钦定：截图质量优于机器截图），README 首图正式图随仓；`engine/docker-compose.yaml` 弱密码 `onetake_dev_2026` 由大王确认后处置；出包前 `git status --porcelain` 必须为空。
4. 提交纪律：scoped commit；无远端，不推送。
5. 说明：`engine/scripts/governance` 下已有内部发布脚本，但面向引擎内部治理，不作为本仓顶层发行闸；可借鉴其清单校验思路。

## 3. 执行顺序

| 波次 | 内容 | 依赖 | 产出 | 状态 |
|---|---|---|---|---|
| W1 | B1 载荷剥离 + 审计器 | - | 干净 payload 清单 | ✅ commit 12614ed |
| W2 | B2 打包器 v2 | W1 | 可复现 zip + sha256 + 清单 | ✅ 演练通过（2 次 sha256 一致）待提交 |
| W3 | B3 版本结算 | W2（出包日定版本日期） | 0.2.0 元数据 | ✅ commit 87f76a1 + tag v0.2.0 + 正式包 |
| W4 | B4 宿主验证 | 可与 W3 并行 | 验证结论回写 | ⚠️ 部分：安装 smoke 过；宿主起服务/注册本机无法验，INSTALL_MATRIX 已标 unverified |
| W5 | B5 发布闸 + 清理 + 出包 | W1-W4 | `release_check` 全绿 + `v0.2.0` | ✅ commit 441128e，全闸 PASS |

## 4. 完成定义（DoD）

- [x] payload 零私域路径，审计器全绿（W1 ✅：1547 文件，.qoder/.cursor=0，engine/data 仅 4 白名单）
- [x] `release_check.py` 全绿（W5 ✅：7 项检查全 PASS，commit 441128e）
- [x] zip + sha256 + 清单落盘，自检通过，可复现（重出包 dist/siqqis-0.2.0.zip：1531 条目、sha256 `fc09ff6e…859143e`、零私域/零 OneTake、self_check 全绿；旧包 1555 条目含 OneTake 残留已覆盖）
- [x] 版本五处一致（`.version` / manifest / README / CHANGELOG / tag v0.2.0）（W3 ✅）
- [x] fresh + upgrade 安装 smoke 通过（W3/W4 ✅：正式包 fresh 1541 文件 + upgrade 保留运行数据；宿主起服务本机未验）
- [x] 宿主验证结论回写，未验证项仍标 `unverified`（W4 ✅：INSTALL_MATRIX 新增 0.2.0 复验表，起服务/注册标 not_verified/unverified）
- [x] 工作树 clean，图片处置留痕（W5 ✅：5 张图片全保留提交；docker-compose 弱密码待大王确认）
- [x] CHANGELOG `[0.2.0] - 2026-12-07` 完成（W3）

## 5. 风险与回滚

| 风险 | 缓解 | 回滚 |
|---|---|---|
| 白名单过严导致引擎启动失败 | staging 跑 `verify_engine.py` + fresh/upgrade smoke | 放宽对应白名单条目并重跑 |
| 升级覆盖用户运行数据 | 保留既有 merge 逻辑（engine/data 不覆盖）并测试 | 恢复上一版回执与备份 |
| 私域文件漏检 | 构建期 `audit_payload.py` 硬拒 + 人工复核清单 | 撤回产物，修复清单重出 |
| 图片误删 | 大王钦定全保留并提交；从 git 恢复 | 无需回滚 |
| 发行后发现问题 | 本地撤回 dist 产物，文档标注 | 重打补丁版本 |

## 6. 附录：关键命令

```bash
# 载荷预检（不写盘）
python install.py --host generic --target "$TEMP/siqqis_probe" --dry-run --json

# 测试
python -m unittest discover -s tests -q

# 纯净度（用户面）
python scan_purity.py

# 工作树
git status --porcelain

# 出包（B2 完成后）
python scripts/release.py

# sha256 复核
python -c "import hashlib,pathlib; p=pathlib.Path('dist/siqqis-0.2.0.zip'); print(hashlib.sha256(p.read_bytes()).hexdigest())"
```

## 7. 变更记录

- 2026-12-07 初稿：基于发行状态复查结论落盘；5 项阻塞替代原“三件套”判断。
- 2026-12-07 修订：审阅后补三处——B1 排除表加 `engine/deploy/siqqis-plugin` 旧副本 + `engine/data` 公共种子正向清单；B2 构建源叠加排除表三步化；B5 纯净度闸先修 `.env*.example` 误报。
- 2026-12-07 W1 执行：payload_scope.py + audit_payload.py 落盘，install.py 接入；载荷 1718→1547，私域全清；审计 PASS、scan_purity ok、verify_engine ok、测试 4 项通过；commit 12614ed。待决：docker-compose 弱密码 `onetake_dev_2026`（W5 处置）。
- 2026-12-07 大王钦定：5 张截图图片全部保留并提交（截图质量优于机器截图），B5 图片处置条款改为「保留并提交」，不再移出删除。
- 2026-12-07 W2 执行：release.py v2 重写（7 道闸：版本一致/测试/clean/ls-files/审计/确定性构建/自检）；临时克隆演练 2 次构建 sha256 一致 `86059bd6…c64e`、1551 文件、releasable=true；修复 zip 条目排序 bug（Path 排序→字符串排序）；版本门禁与 clean 门禁均实测拒绝生效。
- 2026-12-07 W3 执行：bump 0.2.0 + CHANGELOG 结算 + README 标识；commit 87f76a1；annotated tag v0.2.0；正式包 dist/siqqis-0.2.0.zip（1555 文件、32.2MB、sha256 `7ca6af0c…47e2a18`）+ .sha256 + manifest.json；产物验收零私域、版本三处一致、解包 smoke verify_engine ok + install dry-run 1541 文件。五处版本一致。
- 2026-12-07 W4 执行：正式包 fresh install 通过（1541 文件、回执 version 0.2.0）、upgrade 运行数据保留（user_probe.json w4-kept）；宿主起服务验证因本机 8099/8888 被占用 + 隔离端口后台启动被执行环境安全策略拦截，未验成 → INSTALL_MATRIX 如实标 not_verified/unverified，不宣称宿主自动加载。
- 2026-12-07 W5 执行：release_check.py 一键闸（7 项：版本/测试/clean/payload-scope/purity/audit/release）全 PASS；scan_purity 修两处误报（dist/ 构建物跳过、.env.example 模板非密钥）。commit 441128e。
- 2026-12-07 post-release 去 OneTake 化：大王钦定「我们已经不是 onetake 了，是硅炁」→ 选「发行包全剔除」方案。payload_scope 排除 `engine/docker-compose.yaml` + 整个 `engine/deploy/`（onetake systemd/nginx + openmaic/qnap 栈），源码保留作历史参考。载荷 1522→1517（install 口径），zip 1555→1531 条目。commit 78879cf；tag v0.2.0 重打指向 78879cf；正式包重出，sha256 `fc09ff6e…859143e`，零 OneTake 命名 / 零 deploy / 零弱口令。干净克隆 release_check 全 PASS。