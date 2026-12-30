# 守护 / 自愈 / 夜巡 SOP

> 0.6.4 起后台周期能力由 `core_scheduler` 承担（无旧 8099 守护进程 / 无旧控制台）。调度周期默认 2 小时（`SIQQIS_CORE_SCHEDULE_INTERVAL_S=7200`），due 类任务按各自 cadence 执行。

## 1. core_scheduler 已接周期任务

| 任务 | 命令 | cadence | 说明 |
|---|---|---|---|
| 健康检查 + 硬不变量 | `governance_health_check --quick` → `product_invariants_probe` | 每周期 | 8 条产品硬不变量 |
| PATROL-7 反馈健康 | `feedback_analyzer health --days 1` | 每周期 | 反馈分 / critical / 建议 |
| 连仓脉动 | `repo_pulse.py --json` | 每周期 | 注册表仓只读探测 |
| 知识图谱刷新 | `build_product_kg.py --json` | 每周期 | docs/repos/code/memory → KG |
| 防壁巡检 | `firewall/detector.py --scan --json` | 每周期 | 判定写 `engine/data/firewall/latest_verdict.json` |
| PATROL-33 记忆导入 | `memory_cli.py ingest --scope user --json` | 6h | 宿主记忆目录只读导入 |
| PATROL-40 周度复盘 | `weekly_review_orchestrator.py` | 7d | 复盘编排 |
| RSI 五相位 | EVO-STEP/TRIAGE/VERIFY/METHOD-CADENCE/INTENT-METRICS | 每周期 | 只记 rc |
| **guardian 单 tick** | `guardian/guardian_loop.py --single-tick` | 6h | 心跳 / 呼吸 / 防壁扫描 / advisory |
| **self_heal 体检** | `self_heal/medic_entry.py check` | 6h | 只读体检（ledger/心跳新鲜度） |
| **nightwatch 观察** | `nightwatch/watchman.py --once --dry-run` | 24h | 只观察不唤醒（无自动拉起） |
| **survival 血缘快照** | `survival/snapshot_lineage.py --digest-only` | 24h | 仅当 `engine/data/king_evolution/lineage.jsonl` 存在；缺失记 `no_lineage` |

- 状态文件：`engine/data/runtime/siqqis_core_scheduler_state.json`（`cycles` / `last_run.executed` / 各 `last_*_at`）。
- 单项失败只记 rc，不杀进程、不阻断其它任务。
- 关闭调度：`SIQQIS_CORE_SCHEDULER=off`。

## 2. 手动触发（按需）

```powershell
python engine/scripts/guardian/guardian_loop.py --single-tick
python engine/scripts/self_heal/medic_entry.py check
python engine/scripts/self_heal/medic_entry.py diagnose --symptom symptom:daemon_dead
python engine/scripts/nightwatch/watchman.py --once --dry-run
```

- `medic_entry.py heal --execute` 需叠加 `--confirm-king-order`（用户明令闸），默认不开。
- 不在默认调度内：guardian `--continuous` 常驻（桌宠场景由 core_scheduler 周期 tick 代替）、`spawn_subagent` 唤醒类动作。

## 3. 边界

- 只读/低风险任务才进默认调度；破坏性动作（heal 真执行、restore）必须显式命令行 + 用户确认。
- 结果诚实：缺数据/缺前置记 `rc` 或 `reason`，不补绿。
