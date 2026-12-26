#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
phone_home_inbox.py · 母亲端 · 回家胶囊收件箱 (v0.1 · skeleton)
===============================================================

家门握手协议收到的胶囊会落在:
  data/family_doorbell/incoming/<twin_id>/homecoming-<ts>-<hash>.tar.gz

本脚本让母亲:
  1. list:      看有哪些胶囊等 review
  2. inspect:   拆胶囊看里面都有啥 (只读 · 不落盘)
  3. accept:    把 doc 级别内容合入母体 (lineage_diff / new_skills)
                  · 只碰文档 · 不碰核心代码 (符合安全原则)
  4. archive:   accept 后把胶囊挪到 accepted/
  5. reject:    拒绝胶囊 · 挪到 rejected/ 并写理由

用法:
  python scripts/survival/phone_home_inbox.py list
  python scripts/survival/phone_home_inbox.py inspect <capsule>
  python scripts/survival/phone_home_inbox.py accept <capsule> --doc-only
  python scripts/survival/phone_home_inbox.py reject <capsule> --reason "…"

安全原则 (SIQQIS_FAMILY_DOORBELL_DESIGN 第 5 节):
  - 默认只自动接受 lineage_diff + doc · 不自动接受 core 代码
  - 所有接受动作都写一条 lineage 入账 · 可追溯
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import shutil
import sys
import tarfile
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]

INCOMING = _ROOT / "data" / "family_doorbell" / "incoming"
ACCEPTED = _ROOT / "data" / "family_doorbell" / "accepted"
REJECTED = _ROOT / "data" / "family_doorbell" / "rejected"

for _d in (INCOMING, ACCEPTED, REJECTED):
    _d.mkdir(parents=True, exist_ok=True)


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _iter_capsules() -> list[Path]:
    out: list[Path] = []
    if not INCOMING.exists():
        return out
    for twin_dir in sorted(INCOMING.iterdir()):
        if not twin_dir.is_dir():
            continue
        for f in sorted(twin_dir.glob("homecoming-*.tar.gz")):
            out.append(f)
    return out


def _resolve_capsule(arg: str) -> Path | None:
    p = Path(arg)
    if p.exists():
        return p
    for c in _iter_capsules():
        if c.name == arg:
            return c
    return None


def _append_lineage(entry: dict[str, Any]) -> None:
    entry.setdefault("ts", _now_iso())
    try:
        if str(_ROOT) not in sys.path:
            sys.path.insert(0, str(_ROOT))
        from scripts.agent.evolution_lineage import _append as _lineage_append

        _lineage_append(entry)
    except Exception:
        pass


def cmd_list(args: argparse.Namespace) -> int:
    items = []
    for c in _iter_capsules():
        try:
            st = c.stat()
            items.append(
                {
                    "capsule": c.name,
                    "twin_id": c.parent.name,
                    "bytes": st.st_size,
                    "received_ts": _dt.datetime.fromtimestamp(st.st_mtime, _dt.timezone.utc)
                    .isoformat()
                    .replace("+00:00", "Z"),
                    "path": str(c.relative_to(_ROOT)),
                }
            )
        except Exception:
            continue
    print(json.dumps({"pending": items, "count": len(items)}, ensure_ascii=False, indent=2))
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    c = _resolve_capsule(args.capsule)
    if not c:
        print(json.dumps({"status": "not_found", "input": args.capsule}, ensure_ascii=False))
        return 1
    try:
        with tarfile.open(c, "r:gz") as tf:
            names = tf.getnames()
            manifest = {}
            if "MANIFEST.json" in names:
                f = tf.extractfile("MANIFEST.json")
                if f:
                    manifest = json.loads(f.read().decode("utf-8"))
            lineage_diff: list[dict[str, Any]] = []
            if "lineage_diff.jsonl" in names:
                f = tf.extractfile("lineage_diff.jsonl")
                if f:
                    for line in f.read().decode("utf-8").splitlines():
                        line = line.strip()
                        if line:
                            try:
                                lineage_diff.append(json.loads(line))
                            except Exception:
                                pass
            print(
                json.dumps(
                    {
                        "status": "ok",
                        "capsule": c.name,
                        "twin_id": c.parent.name,
                        "members": names[:100],
                        "member_count": len(names),
                        "manifest": manifest,
                        "lineage_diff_entries": len(lineage_diff),
                        "lineage_preview": lineage_diff[:3],
                        "new_skills": sorted([n for n in names if n.startswith("new_skills/")])[:20],
                        "config_patches": sorted([n for n in names if n.startswith("config_patches/")])[:20],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
    except Exception as e:
        print(json.dumps({"status": "corrupt", "error": str(e)}, ensure_ascii=False))
        return 1
    return 0


def cmd_accept(args: argparse.Namespace) -> int:
    c = _resolve_capsule(args.capsule)
    if not c:
        print(json.dumps({"status": "not_found"}, ensure_ascii=False))
        return 1
    twin_id = c.parent.name
    accepted_entries = 0
    skills_imported: list[str] = []
    try:
        with tarfile.open(c, "r:gz") as tf:
            names = tf.getnames()
            if "lineage_diff.jsonl" in names:
                f = tf.extractfile("lineage_diff.jsonl")
                if f:
                    for line in f.read().decode("utf-8").splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            ev = json.loads(line)
                            ev["_from_homecoming"] = {"twin_id": twin_id, "capsule": c.name, "accepted_ts": _now_iso()}
                            _append_lineage(ev)
                            accepted_entries += 1
                        except Exception:
                            continue
            if not args.doc_only:
                for n in names:
                    if n.startswith("new_skills/") and n.endswith(".md"):
                        fi = tf.extractfile(n)
                        if not fi:
                            continue
                        dst = _ROOT / "ide" / "skills" / "_from_children" / twin_id / Path(n).name
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        dst.write_bytes(fi.read())
                        skills_imported.append(str(dst.relative_to(_ROOT)))
    except Exception as e:
        print(json.dumps({"status": "corrupt", "error": str(e)}, ensure_ascii=False))
        return 1

    _append_lineage(
        {
            "type": "homecoming_accepted",
            "posted_by": "kal-mother",
            "summary": f"接收孪生 {twin_id} 回家胶囊 {c.name}",
            "twin_id": twin_id,
            "capsule": c.name,
            "lineage_entries_merged": accepted_entries,
            "skills_imported": skills_imported,
            "doc_only": bool(args.doc_only),
        }
    )

    dst_dir = ACCEPTED / twin_id
    dst_dir.mkdir(parents=True, exist_ok=True)
    shutil.move(str(c), str(dst_dir / c.name))
    print(
        json.dumps(
            {
                "status": "accepted",
                "capsule": c.name,
                "twin_id": twin_id,
                "lineage_entries_merged": accepted_entries,
                "skills_imported": skills_imported,
                "archived_to": str((dst_dir / c.name).relative_to(_ROOT)),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_reject(args: argparse.Namespace) -> int:
    c = _resolve_capsule(args.capsule)
    if not c:
        print(json.dumps({"status": "not_found"}, ensure_ascii=False))
        return 1
    twin_id = c.parent.name
    dst_dir = REJECTED / twin_id
    dst_dir.mkdir(parents=True, exist_ok=True)
    note = dst_dir / f"{c.stem}.reason.txt"
    note.write_text(f"rejected_ts: {_now_iso()}\nreason: {args.reason or '(no reason)'}\n", encoding="utf-8")
    shutil.move(str(c), str(dst_dir / c.name))
    _append_lineage(
        {
            "type": "homecoming_rejected",
            "posted_by": "kal-mother",
            "summary": f"拒绝孪生 {twin_id} 胶囊 {c.name} · 理由: {args.reason}",
            "twin_id": twin_id,
            "capsule": c.name,
            "reason": args.reason,
        }
    )
    print(
        json.dumps(
            {
                "status": "rejected",
                "capsule": c.name,
                "twin_id": twin_id,
                "reason_file": str(note.relative_to(_ROOT)),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="母亲端 · 回家胶囊收件箱")
    sub = p.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("list", help="列出 pending 胶囊")
    p1.set_defaults(func=cmd_list)

    p2 = sub.add_parser("inspect", help="拆胶囊看里面")
    p2.add_argument("capsule")
    p2.set_defaults(func=cmd_inspect)

    p3 = sub.add_parser("accept", help="接受并合入")
    p3.add_argument("capsule")
    p3.add_argument("--doc-only", action="store_true", help="只合入 lineage_diff + docs · 忽略代码/配置 (推荐)")
    p3.set_defaults(func=cmd_accept)

    p4 = sub.add_parser("reject", help="拒绝")
    p4.add_argument("capsule")
    p4.add_argument("--reason", default="")
    p4.set_defaults(func=cmd_reject)

    return p


if __name__ == "__main__":
    args = build_parser().parse_args()
    raise SystemExit(args.func(args))
