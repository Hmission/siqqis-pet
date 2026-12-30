# 备份恢复与血缘 SOP

> 覆盖 `engine/scripts/survival/`。默认只调度只读/低风险的 `snapshot_lineage.py --digest-only`（有 lineage 才跑）；出生胶囊、回家、恢复均显式触发。

## 1. 脚本清单

| 脚本 | 作用 | 默认调度 |
|---|---|---|
| `survival/snapshot_lineage.py` | lineage 双轨备份（digest + capsule） | 24h `--digest-only`（无 `lineage.jsonl` 时 `no_lineage`） |
| `survival/restore_lineage.py` | 从备份恢复 lineage | 手动 |
| `survival/birth_capsule.py` | 生成出生胶囊（下一代孪生胚胎） | 手动 |
| `survival/phone_home.py` | 打包家书/回传产物 | 手动 |
| `survival/family_keys.py` | 家庭门铃/签名钥匙 | 手动 |

## 2. 快照

```powershell
# 只做 digest（默认调度同款；lineage 缺失会报错不写）
python engine/scripts/survival/snapshot_lineage.py --digest-only

# 双轨（digest + capsule）
python engine/scripts/survival/snapshot_lineage.py

# 指定日期（UTC）
python engine/scripts/survival/snapshot_lineage.py --date 2026-12-30
```

- 前置：`engine/data/king_evolution/lineage.jsonl` 存在（由演化/路由/回写产生）；缺失时任务在调度中记 `survival.reason=no_lineage`，不报红。
- 产物：digest 文档与 capsule 压缩包写 `engine` 数据根对应目录（按脚本内 `ROOT` 相对路径）；运行数据不入 git。

## 3. 恢复与胶囊（显式操作）

```powershell
python engine/scripts/survival/birth_capsule.py --help
python engine/scripts/survival/phone_home.py --help
python engine/scripts/survival/restore_lineage.py --help
```

- 恢复前先备份当前数据（复制 `engine/data/`）；恢复属破坏性操作，需用户明确确认。
- 旧包铁律保留：不向远端强推、不碰密钥文件、不写他人私域目录。

## 4. 日常检查

- `python scripts/siqqis_ops.py verify --json`：确认数据种子与核心文件完整。
- 调度状态：`engine/data/runtime/siqqis_core_scheduler_state.json` 的 `last_run.survival` 与 `last_survival_snapshot_at`。
