---
name: cursor-cleanup
version: "1.0.0"
description: Diagnose and fix Cursor editor slowdowns caused by bloated state.vscdb SQLite database. Run probes, delete abandoned backups, snapshot the main DB, slim old conversation rows (7-day time-window mode), and inject deleted conversation metadata into the knowledge graph. Use when the user reports Cursor freezing, slow window switching, window lag, database bloat, or mentions Cursor 卡顿、窗口切换慢、state.vscdb 瘦身、数据库清理、Cursor 清理、清除旧对话.
D-FORMAT: v3
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->


<!-- D-FORMAT:v3 -->

# Cursor Cleanup — DB Slim & Knowledge Graph Retention

## Decision Tree

```
User reports: Cursor slow / freeze / window lag
  │
  ├─ First time or unsure → Step 0: Probe (read-only, 2s)
  │     python scripts/diag/cursor_user_data_probe.py
  │     python scripts/diag/channel_health.py
  │
  ├─ state.vscdb > 10 GB OR window switch lag → Full chain (Steps 1-5)
  │     powershell -ExecutionPolicy Bypass -File _run_slim_chain.ps1
  │     (Cursor MUST be fully closed first)
  │
  ├─ Just backup files accumulated → Step 1 only
  │     python scripts/agent/cursor_user_data_archive.py run --tiers all --force-online
  │
  └─ Nuclear: factory reset (preserves login + settings)
        python scripts/agent/cursor_factory_reset.py run --commit-delete
```

## Composer-protect mode (recommended · pinned + main repo top 20)

Cursor stores session titles in `ItemTable` key `composer.composerHeaders` → `allComposers[]`.  
Pinned titles (exact name match) + the **latest 20** sessions for the main workspace (`<旧项目目录>`) are **protected**; all other `bubbleId` / `checkpointId` / `composerData` rows in `cursorDiskKV` are deleted.

- Pinned list SSOT: `data/cursor_user_data_index/pinned_composer_names.txt` (one title per line).
- Verify matches (read-only, Cursor may stay open): `python scripts/diag/match_pinned_composers.py`
- `agentKv` blobs are **not** tied to composerId in the key; they are skipped unless you pass `--trim-agentkv-ratio` (high risk).

Manual:
```powershell
python scripts/agent/cursor_main_db_slim.py slim --dry-run --composer-protect --export-graph data/tmp/conversations_to_delete.jsonl
python scripts/agent/cursor_main_db_slim.py slim --commit --composer-protect
```

## Full 5-Step Slim Chain

When `state.vscdb` exceeds 10 GB or window switching is noticeably slow, run the full chain. Cursor must be **completely closed** (all `Cursor.exe` processes killed).

### Quick: One-liner
```powershell
powershell -ExecutionPolicy Bypass -File <旧项目目录>\_run_slim_chain.ps1
```

### Step-by-step (manual control)
```powershell
# 1. Delete abandoned backups (safe, instant ~65 GB)
python -c "import os,glob; base=os.path.join(os.environ['APPDATA'],'Cursor','User','globalStorage');
[os.remove(os.path.join(base,f)) for f in os.listdir(base) if f.startswith('state.vscdb.bak') or f=='state.vscdb.backup']"

# 2. Snapshot main DB to cold storage (~10 min)
python scripts/agent/cursor_main_db_slim.py snapshot

# 3. Dry-run + export old conversation metadata
python scripts/agent/cursor_main_db_slim.py slim --dry-run --keep-days 7 --export-graph data/tmp/conversations_to_delete.jsonl

# 4. Commit DELETE + VACUUM (3~15 min)
python scripts/agent/cursor_main_db_slim.py slim --commit --keep-days 7

# 5. Inject deleted conversation metadata into knowledge graph
python scripts/agent/cursor_user_data_to_graph.py ingest-conversations --input data/tmp/conversations_to_delete.jsonl
```

## Slim Modes

| Mode | Flag | Behavior |
|------|------|----------|
| Time-window (recommended) | `--keep-days 7` | Parse value JSON timestamps; keep rows updated within N days |
| Ratio (legacy) | `--keep-ratio 0.5` | Keep newest 50% rows by rowid |

Time-window extracts timestamps from JSON fields: `timestamp` → `lastInteractionTime` → `createdAt` → `created` → `updatedAt` → `lastAccessed`. Rows without parseable timestamps are kept (conservative).

## Per-Prefix Retention Days

| Prefix | Days | Rationale |
|--------|------|-----------|
| bubbleId | 7 | Chat bubbles, fast rotation |
| composer | 7 | Editor sessions |
| composerData | 14 | Large editor blobs |
| agentKv | 14 | Agent state |
| checkpointId | 30 | Checkpoints, longest |

## Safety

- All destructive operations require a snapshot < 6 hours old
- `state.vscdb` is NEVER touched while Cursor is running (hard gate)
- Timestamp extraction is conservative: unparseable rows are KEPT
- Cold storage at `<冷备目录>/` allows full restore
- `data/tmp/conversations_to_delete.jsonl` preserves conversation metadata in the knowledge graph

## Verification

After cleanup:
```powershell
python scripts/diag/cursor_user_data_probe.py
python scripts/diag/channel_health.py
```

Success indicators: state.vscdb < 5 GB, window switching under 1 second.

## Additional Resources

- Full SOP: docs/platform/CURSOR_USER_DATA_CLEANUP_SOP.md（原母仓文档未随包）
- Freeze survival: docs/platform/CURSOR_CHANNEL_FREEZE_SURVIVAL_SOP.md（原母仓文档未随包）

## 跨仓回退声明（ADR-0393 锚 · 仅投影到非母仓时生效）

跨仓回退：`CURSOR_USER_DATA_CLEANUP_SOP.md`、`CURSOR_CHANNEL_FREEZE_SURVIVAL_SOP.md` 为母仓专属文档，连仓无此件（文档体系属该仓自治面，母仓不投影）；在连仓按「母仓 siqqis-mother + 仓内路径」回母仓查原文，不得视为本地断链、不得在连仓建副本。

本锚在母仓自身投影时不生效（引用本就可解析），故不削弱本仓闭包判据。
