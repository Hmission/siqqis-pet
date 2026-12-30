---
name: qoder-memory-sync
description: "Qoder 记忆只读状态与 9D ingest — 查看休眠桥接证据、将宿主文件"
version: "2.1.0"
---
<!-- D-FORMAT:v3 -->
<!-- owned-by: nine_d_memory_bus · 宿主只读镜像 · 显式桥接休眠 -->
<!-- created: 2026-06-20 · updated: 2026-11-25 · adr: ADR-0227, ADR-0400 -->

# Qoder 记忆只读状态与 9D Ingest

## 定位

本技能只做两件事：**只读查看宿主/桥接状态**，以及**在授权任务中把宿主 `.md` 镜像 ingest 到 9D**。它不是宿主同步写工具，不消费清单写原生存储，不删除宿主记忆。

当前契约：

- Qoder 原生（native）owns 宿主 `.md`、`MEMORY.md` 与原生索引；SIQQIS 不写、不删、不重建，不绕过账号 rollout。
- 9D 是**只读宿主镜像＋检索层**；host ingest 只写 9D，必须 `sync_to_qoder=False`。
- `create_memory`、`upsert_memory_by_stable_id`、`update_memory` 默认 `sync_to_qoder=False`；只有调用方显式传 `True` 才写 dormant manifest，绝不写宿主。
- JSON 存储/检索适配器保持 active；PG 适配器为 conditional，仅在显式启用且通过真库 canary 后报告通过，否则 SKIP。
- bridge manifest/index/snapshot 与显式同步函数为 **dormant explicit-only**：能力保留，但没有默认 outbound 消费方。
- 缺失、损坏或未执行证据是 **UNKNOWN**，不是空成功；KG candidate relations 只是发现线索，不是证明。

## 触发条件

- 用户说「查看记忆状态」「记忆同步」「memory sync」「消费待同步清单」时，先按只读状态诊断处理，不得自动写宿主。
- 用户明确授权「从宿主回流到 9D」「刷新 9D 镜像」时，按 ingest 步骤处理。
- gate/route/return 后发现 pending 清单时，只报告 dormant 证据，不执行宿主写入或删除。

## 1. 先核产权与宿主门控

只读检查 `config/ide_hosts.json` 的宿主声明与现有 runtime evidence：

- 原生/插件状态只能是 enabled、disabled 或 unknown；unknown 不得猜成 enabled。
- 插件是否激活由账号 rollout 决定；不得改本地配置/env 绕过门控。
- 无论宿主门控如何，SIQQIS 都不得写宿主 `.md`、`MEMORY.md` 或原生索引。

## 2. 只读检查休眠桥接状态

```python
from scripts.agent.qoder_memory_bridge import get_sync_status, read_sync_manifest

def unknown(reason):
    print({"state": "UNKNOWN", "reason": reason})
    raise SystemExit(2)

try:
    status = get_sync_status()
    manifest = read_sync_manifest()
except Exception as exc:
    unknown(f"bridge evidence unreadable: {type(exc).__name__}")

if not isinstance(status, dict) or not status:
    unknown("bridge status evidence missing")
if manifest is None:
    unknown("sync manifest missing")
if not isinstance(manifest, dict) or "synced" not in manifest or "pending" not in manifest:
    unknown("sync manifest schema corrupt")
if manifest["synced"] is True:
    print({"state": "DORMANT", "reason": "historical confirmation only; no active consumer proven"})
else:
    print({
        "state": "DORMANT",
        "pending": manifest["pending"],
        "deletion_candidates": manifest.get("deletion_candidates", []),
        "reason": "explicit bridge has no approved default consumer",
    })
```

报告边界：

- pending 存在不代表应同步；`deletion_candidates` 是候选，不是宿主删除指令。
- 清单存在、文件新鲜或历史 `synced=true` 都不证明当前有活跃消费方。
- 当前技能**不调用** `mark_synced`。未来只有真实消费方返回真实 `qoder_memory_id`、所有必需 9D 写入成功且删除候选均获显式确认时，才可另行走显式确认流程。
- 不手工编辑 `data/memory_bus_state/` 来“修复”状态；损坏交存储失败闭合与 UNKNOWN 报告。

## 3. 授权后执行宿主 → 9D ingest

仅在任务明确授权写入 9D 时执行；生产 ingest 遵循该波次的备份/哈希与 canary 要求。先解析现存宿主根，再由既有 importer 读取宿主文件：

```python
import subprocess
import sys
from pathlib import Path
from scripts.governance.memory_index_budget import resolve_root

root = Path(resolve_root(scope="project"))
if not root.is_dir():
    print({"state": "UNKNOWN", "reason": "host memory root missing"})
    raise SystemExit(2)

result = subprocess.run([
    sys.executable,
    "scripts/agent/qoder_memory_importer.py",
    "ingest-files",
    str(root),
])
raise SystemExit(result.returncode)
```

ingest 契约：

- 直接读宿主 `.md`，只更新 9D；不写宿主索引，不删除宿主文件，不触发默认 outbound。
- importer 的 host ingest 使用 `sync_to_qoder=False`；不得改成 True。
- 源根缺失、枚举失败、读取失败、9D 存储损坏或 importer 非零退出均为失败/UNKNOWN，不得解释成“没有记忆”或“同步成功”。
- ingest 成功只证明本次 9D 镜像写入结果，不证明原生索引、插件或 dormant bridge 健康。

## 4. KG 与证据判读

- KG candidate relations 只能帮助发现相关记忆/文档；结论必须回到源文件、9D 记录或真实运行产物核验。
- KG 返回空、错误或无法返回有效 ID/内容时，报告 unavailable/UNKNOWN；不得插入空占位或把候选当已证实事实。
- `711_checks` 的每一维没有真实证据时保持 `null`/UNKNOWN；未执行的探针不得写成已执行。

## 5. 投影与回滚边界

- 本文件是源技能：`.qoder/skills/qoder-memory-sync/SKILL.md`。
- `.qoder/skills/qoder-memory-sync/SKILL.md` 是生成投影，**禁止手改**。源审完后由控制器单独执行 `python scripts/agent/export_ide_assets.py skills --apply --host qoder`；本执行窗口只改源文件并报告待投影。
- 文档/技能回退只回退源文件，不触碰宿主记忆、生产数据或 `.qoder` 镜像。
- 任何后续回退都不得恢复宿主写路径、用空存储掩盖损坏或删除 pre-ingest 备份。

## 代码与契约指针

- 桥接模块：`scripts/agent/qoder_memory_bridge.py`
- 宿主 importer：`scripts/agent/qoder_memory_importer.py`
- 休眠状态根：`data/memory_bus_state/qoder_sync.json` · `data/memory_bus_state/qoder_memory_index.json`
- 快照工具：`data/memory_bus_snapshots/`（保留，非宿主投影入口）
- SSOT：`docs/platform/MEMORY_SYSTEM_ARCHITECTURE_SSOT.md`
- ADR：`docs/adr/ADR-0227_9D_QODER_MEMORY_BRIDGE.md` · `docs/adr/ADR-0400_MEMORY_CHAIN_STATE_SEPARATION_AND_OBSERVABILITY_TRUTH.md`
- P0–P3 验收/回滚：`docs/superpowers/plans/PLAN_2026_11_25_MEMORY_CHAIN_REPAIR_EXECUTION.md`
