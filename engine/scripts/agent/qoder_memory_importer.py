#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Qoder 记忆导入器 — SIQQIS_CORE 侧记忆管家（2026-09-28 立 · 大王令"记忆主权归 SIQQIS_CORE"）。

背景（2026-09-28 实况勘察）：
- Qoder 记忆正文存云端账号；本地 .zap 仅为 bleve/scorch 索引（term 流，正文有损）；
- 标题树在 SharedClientCache/index/memory_topic_tree/<scope-hash>.json 完整可读；
- 旧 ADR-0227 清单式同步桥（qoder_sync.json）已死（文件不存在·零流），
  本工具取代之：快照对账 + 正文渐进囤积 + 直写 9D。

模式：
  snapshot   复制最新标题树快照进 data/agent_memory/（按 scope 自动定位）
  audit      树 vs 9D 对账 → data/agent_memory/qoder_memory_audit.json（缺口全景）
  ingest     读正文缓存 JSONL 批量写 9D（去重幂等）

正文囤积通道（会话侧）：SearchMemory 拉取 → 把返回的 {title, content, category}
逐条写入 data/agent_memory/qoder_text_cache.jsonl → 本工具 ingest 落 9D。

用法：
  python scripts/agent/qoder_memory_importer.py snapshot
  python scripts/agent/qoder_memory_importer.py audit
  python scripts/agent/qoder_memory_importer.py ingest data/agent_memory/qoder_text_cache.jsonl
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(BASE_DIR))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

QODER_TREE_DIR = Path.home() / "AppData" / "Roaming" / "QoderCN" / "SharedClientCache" / "index" / "memory_topic_tree"
MEM_DIR = BASE_DIR / "data" / "agent_memory"
AUDIT_FILE = MEM_DIR / "qoder_memory_audit.json"
SCOPE_MATCH = "siqqis_core"  # scope_id 包含（大小写不敏感）


def _norm(title: str) -> str:
    """标题归一化：去空白/标点差异，用于对账去重。"""
    return re.sub(r"[\s·\-—_:：,，。.()（）\[\]【】]+", "", (title or "").strip().lower())


def _flatten_tree(tree: list, prefix: tuple = ()) -> list[dict]:
    out: list[dict] = []
    for node in tree or []:
        name = node.get("name", "")
        if node.get("type") == "memory":
            out.append({"path": list(prefix), "title": name})
        else:
            out.extend(_flatten_tree(node.get("children", []), prefix + (name,)))
    return out


def find_scope_tree() -> Path | None:
    """在 Qoder 标题树目录中找 f:/SIQQIS_CORE 的 scope 树文件（取最大者）。"""
    if not QODER_TREE_DIR.exists():
        return None
    best: tuple[int, Path] | None = None
    for p in QODER_TREE_DIR.glob("*.json"):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        scope = str(data.get("scope_id", "")).lower().replace("\\", "/")
        if SCOPE_MATCH in scope:
            size = p.stat().st_size
            if best is None or size > best[0]:
                best = (size, p)
    return best[1] if best else None


def cmd_snapshot() -> int:
    tree_file = find_scope_tree()
    if not tree_file:
        print("[snapshot] FAIL: 未找到 f:/SIQQIS_CORE 的 Qoder 标题树")
        return 1
    MEM_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d")
    dest = MEM_DIR / f"qoder_memory_topic_tree_f-SIQQIS_{stamp}.json"
    shutil.copy2(tree_file, dest)
    data = json.loads(dest.read_text(encoding="utf-8"))
    n = len(_flatten_tree(data.get("tree", [])))
    print(f"[snapshot] OK: {tree_file.name} -> {dest.name} ({dest.stat().st_size} bytes, {n} memory titles)")
    return 0


def cmd_audit() -> int:
    snapshots = sorted(MEM_DIR.glob("qoder_memory_topic_tree_f-SIQQIS_*.json"))
    if not snapshots:
        print("[audit] FAIL: 无快照，先跑 snapshot")
        return 1
    data = json.loads(snapshots[-1].read_text(encoding="utf-8"))
    qoder_items = _flatten_tree(data.get("tree", []))
    qoder_norm = {_norm(i["title"]): i for i in qoder_items}

    from scripts.agent.nine_d_memory_api import list_memories

    nd_items = list_memories(limit=1000)
    nd_norm = {_norm(i.get("title", "")): i for i in nd_items}

    matched = [t for t in qoder_norm if t in nd_norm]
    missing = [qoder_norm[t] for t in qoder_norm if t not in nd_norm]

    by_cat: dict[str, int] = {}
    for m in missing:
        cat = m["path"][0] if m["path"] else "unknown"
        by_cat[cat] = by_cat.get(cat, 0) + 1

    report = {
        "generated_at": datetime.now().isoformat(),
        "snapshot": snapshots[-1].name,
        "qoder_total": len(qoder_items),
        "nd_total": len(nd_items),
        "matched": len(matched),
        "missing": len(missing),
        "missing_by_top_category": dict(sorted(by_cat.items(), key=lambda kv: -kv[1])),
        "missing_titles": [m["title"] for m in missing[:120]],
    }
    AUDIT_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[audit] qoder={report['qoder_total']} nd={report['nd_total']} matched={report['matched']} missing={report['missing']}")
    print(f"[audit] missing_by_top_category: {report['missing_by_top_category']}")
    print(f"[audit] report -> {AUDIT_FILE}")
    return 0


def cmd_ingest(cache_file: str) -> int:
    path = Path(cache_file)
    if not path.is_absolute():
        path = BASE_DIR / path
    if not path.exists():
        print(f"[ingest] FAIL: {path} 不存在")
        return 1

    from scripts.agent.nine_d_memory_api import create_memory, list_memories

    existing = {_norm(i.get("title", "")) for i in list_memories(limit=1000)}
    ok = skip = fail = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            fail += 1
            continue
        title = item.get("title", "")
        if _norm(title) in existing:
            skip += 1
            continue
        try:
            create_memory(
                title=title,
                content=item.get("content", ""),
                category=item.get("category", ""),
                keywords=item.get("keywords", ""),
                usage_scenario=item.get("usage_scenario", ""),
                sync_to_qoder=False,
            )
            existing.add(_norm(title))
            ok += 1
        except Exception as ex:  # noqa: BLE001
            print(f"[ingest] FAIL {title[:40]}: {ex}")
            fail += 1
    print(f"[ingest] ok={ok} skip(dup)={skip} fail={fail} from {path.name}")
    return 0 if fail == 0 else 1


def _parse_host_md(text: str) -> tuple[dict, str]:
    """解析宿主记忆 .md：返回 (frontmatter 字段, 正文)。无 frontmatter 时字段为空。"""
    m = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n?(.*)$", text, re.S)
    if not m:
        return {}, text.strip()
    fm, body = m.group(1), m.group(2).strip()
    fields: dict = {}
    meta: dict = {}
    in_meta = False
    for line in fm.splitlines():
        if re.match(r"^metadata:\s*$", line):
            in_meta = True
            continue
        kv = re.match(r"^(\w+):\s*(.*)$", line)
        if kv and not line.startswith(" "):
            in_meta = False
            fields[kv.group(1)] = kv.group(2).strip().strip("\"'")
            continue
        sub = re.match(r"^\s+(\w+):\s*(.*)$", line)
        if sub and in_meta:
            meta[sub.group(1)] = sub.group(2).strip().strip("\"'")
    fields["_meta"] = meta
    return fields, body


def list_host_memory_files(root: Path) -> list[Path]:
    """显式枚举宿主记忆文件；权限或 I/O 失败必须向上传播。"""
    files: list[Path] = []
    with os.scandir(root) as entries:
        for entry in entries:
            if entry.name == "MEMORY.md" or not entry.name.endswith(".md"):
                continue
            files.append(root / entry.name)
    return sorted(files, key=lambda p: p.name)


HOST_OWNED_METADATA_KEYS = ("source", "source_file", "source_root")


def _merge_host_metadata(prior: dict | None, host_owned: dict) -> tuple[dict, list]:
    """只刷新宿主自有 metadata 键，保留 9D 治理 metadata 与非空 supersedes。"""
    if not prior:
        return dict(host_owned), []
    merged = dict(prior.get("metadata") or {})
    for key in HOST_OWNED_METADATA_KEYS:
        merged[key] = host_owned[key]
    return merged, list(prior.get("supersedes") or [])


def cmd_ingest_files(root: str = "") -> int:
    """W5 回流：直接读宿主记忆目录 .md → 9D（弃 SearchMemory 依赖）。

    以 host:<filename-stem> 为稳定 ID 原子 upsert：正文变化更新，未变化跳过，
    软删后重现恢复活条目。不删宿主文件、不写宿主索引。
    """
    from scripts.agent import nine_d_memory_store as store
    from scripts.agent.nine_d_memory_api import upsert_memory_by_stable_id
    from scripts.governance.memory_index_face import resolve_root

    mem_root = Path(root) if root else resolve_root(scope="project")
    if not mem_root.is_dir():
        print(f"[ingest-files] FAIL: 目录不存在 {mem_root}")
        return 1

    try:
        host_files = list_host_memory_files(mem_root)
    except OSError as ex:
        print(f"[ingest-files] FAIL enumerate {mem_root}: {ex}")
        return 1

    ok = updated = skip = fail = partial = 0
    for p in host_files:
        sid = f"host:{p.stem}"
        try:
            fields, body = _parse_host_md(p.read_text(encoding="utf-8", errors="replace"))
        except OSError as ex:
            print(f"[ingest-files] FAIL read {p.name}: {ex}")
            fail += 1
            continue
        meta = fields.get("_meta", {})
        title = fields.get("name") or p.stem
        category = meta.get("category") or meta.get("type") or ""
        usage = fields.get("description", "")
        if not body:
            partial += 1
        try:
            existing = store.get_by_stable_id(sid, include_deleted=True)
            host_owned = {
                "source": "host-ingest",
                "source_file": p.name,
                "source_root": str(mem_root.resolve()),
            }
            metadata, supersedes = _merge_host_metadata(existing, host_owned)
            record = upsert_memory_by_stable_id(
                title=title,
                content=body,
                category=category,
                keywords=meta.get("keywords", ""),
                usage_scenario=usage,
                stable_id=sid,
                supersedes=supersedes,
                metadata=metadata,
                sync_to_qoder=False,
            )
            if existing is None:
                ok += 1
            elif record.get("updated_at") != existing.get("updated_at"):
                updated += 1
            else:
                skip += 1
        except Exception as ex:  # noqa: BLE001
            print(f"[ingest-files] FAIL {p.name}: {ex}")
            fail += 1
    print(f"[ingest-files] ok={ok} updated={updated} skip(dup)={skip} fail={fail} partial(empty_body)={partial} root={mem_root}")
    return 0 if fail == 0 else 1


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 0
    mode = argv[0]
    if mode == "snapshot":
        return cmd_snapshot()
    if mode == "audit":
        return cmd_audit()
    if mode == "ingest":
        if len(argv) < 2:
            print("[ingest] 用法: ingest <cache.jsonl>")
            return 1
        return cmd_ingest(argv[1])
    if mode == "ingest-files":
        return cmd_ingest_files(argv[1] if len(argv) > 1 else "")
    print(f"[main] 未知模式: {mode}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))