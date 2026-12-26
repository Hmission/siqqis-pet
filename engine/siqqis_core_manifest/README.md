# siqqis_core_manifest/ — SIQQIS_CORE 发行包文件边界 SSOT

_版本: v0.1 · 初立 2026-04-21_
_主仓位置: `/siqqis_core_manifest/`（醒目位置 · 发行治理唯一 SSOT）_
_承接: `docs/platform/SIQQIS_SIQQIS_V090_BOUNDARY_ROOT_CAUSE_PLAN.md` §三 Phase 2_
_消费方: `<外部仓>\src\siqqissiqqis_core\installer.py` 的 `refresh-bundle` / `install_bundle`_

---

## 〇、是什么

这个目录是 **siqqisSIQQIS_CORE 发行包**组装规则的**权威清单**。每次 `refresh-bundle` 从主仓 OneTakeMVP 回灌发行包基线时，`installer` 按本目录下的清单**逐文件 filter**，不再信任 `bundle_manifest.json` 的目录白名单。

**核心理念**：主仓里的每个文件必须被某一层 claim（core / shared / business / data / vendor / noise）；claim 不到的是 **未归类**，validator 红灯。

## 一、目录内文件

| 文件 | 用途 | 格式 |
|---|---|---|
| `core.txt` | SIQQIS_CORE 内核独占清单（必进 bundle） | 一行一 glob pattern + `#` 注释 |
| `shared.txt` | 基础设施共享清单（按 profile 进 bundle） | 同上 |
| `business_exclusions.txt` | 虽路径命中 core/shared 硬锚、但语义是业务的**显式排除清单**（强制剔出 bundle） | 同上 |
| `denylist.txt` | 兜底红线（永不进 bundle 的 glob —— business / data / vendor / noise 全收） | 同上 |
| `historical_debt.txt` | SIQQIS_CORE 包本体内的业务混入（Phase 4 物理解耦工程债），强制排除 | 同上 |
| `profiles.json` | bundle profile 定义（lite / full-control-plane），引用上面 5 份清单 | JSON |

## 二、Glob 语义约定

- 采用 **`PurePosixPath.match`** 语义（跟 `scripts/governance/check_commercial_release_paths.py` 保持一致）
- `foo/**` 匹配 `foo/` 下任意深度
- `*.py` 只匹配**一层**（不含斜杠）；如要任意层的 `.py` 用 `**/*.py`
- **首次命中为准**（跟 `commercial_release_manifest.json` 一致）
- 路径用 `/` 分隔（Windows 反斜杠会 `_norm` 到正斜杠）

## 二 bis、literal 放行（`core.txt` 单行路径）

`core.txt` 中**单独列出的文件路径**（精确 rel path，而非单靠 `**` 宽泛 glob）用于在 `services/**` 等目录仍被业务排斥规则凝视时，**点名称**放行 `dashboard_snapshot` / Siqqis 只读依赖。installer：**denylist / historical_debt / business_exclusions 先判 · 再判 core literal 命中 → 保留**。W4 起 `siqqis_core/**` 已整体 claim `siqqis_core/services/siqqis/*_body.py`；共享侧仍按 `SIQQIS_BOUNDARY_INVENTORY` 维护 literal。

## 三、层级优先级（installer 过滤算法）

```
输入：主仓所有 tracked files
对每个文件 rel：
  1. 若命中 denylist.txt → 丢弃
  2. 若命中 historical_debt.txt → 丢弃（强制 Phase 4 边界）
  3. 若命中 business_exclusions.txt → 丢弃（语义 override）
  4. 若命中 core.txt → 保留（标 core）
  5. 若命中 shared.txt → 保留（标 shared · 按 profile 决定）
  6. 其他 → 丢弃（默认关闭）
输出：bundle 文件集
```

## 四、新增主仓文件的归类流程

新增任何主仓文件（git add 阶段）→ `siqqis_core_manifest_validator.py` 检查：

- 若命中 denylist / historical_debt / business_exclusions → pass（系统已识别不进包）
- 若命中 core / shared → pass（进包）
- 否则 → **红灯**（要求作者选一层归入 manifest）

## 五、相关锚点

- 边界宪章：`docs/platform/SIQQIS_SIQQIS_V090_BOUNDARY_ROOT_CAUSE_PLAN.md` §2
- 分类清册（归类依据）：`docs/platform/SIQQIS_BOUNDARY_INVENTORY.md`
- 扫描脚本：`scripts/governance/siqqis_core_boundary_scanner.py`
- 验证脚本：`scripts/governance/siqqis_core_manifest_validator.py`
- 商业密级 manifest（正交轴）：`scripts/governance/commercial_release_manifest.json`
- 发行包 installer：`<外部仓>\src\siqqissiqqis_core\installer.py`

## 六、已知边界 · 依赖闭包缺口（2026-09-20 核查登记 · 待修复）

**发现（v0.9.14 实测）**：本清单机制只做"逐文件去留"判定，**不做依赖闭包校验**——`denylist.txt` 的 `scripts/search/**` 全排除 + `core.txt` 23 条 literal 豁免（ADR-0373 问谱运行链）下，发行包 `scripts/search` 仅收 22/63 件：KG 构建链 41 件全缺（build_all_indexes+impl+builders/* 等），且**已收载件自身断链**（`kg_preflight.py` 裸 import 缺失的 `kg_engine` → ModuleNotFoundError 现场实测）；包内 daemon patrol / dashboard / skyeye / king_console / agent_router / git hooks 等 10+ 处引用缺失件。

**缺口本质**：层级优先级（§三）保证"该进的文件进了"，但不保证"进包文件的 import 闭包完整"——对账 missing=0（按清单算）会掩盖功能死链。判据升级建议（待定夺）：投影校验以"文件集 + scripts 内 import 依赖闭包"双口径对表。

**待办（待大王定夺）**：①`scripts/search/**` 整目录收录（63 件 · 根治再漏）或 ②补 41 条 literal（保守）；索引产物维持运行态自建。修复后本节目可关闭。详见 `docs/platform/DEVELOPMENT_LOG.md` 2026-09-20T08:40:00Z 条目与发行治理日志 §6.8。
