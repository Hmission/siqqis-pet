#!/usr/bin/env python3
"""硅炁本地记忆 CLI（跨项目记忆：用户记忆 / 项目记忆）。

用法:
  python engine/scripts/agent/memory_cli.py list [--scope user|project] [--project ID] [--limit N] [--json]
  python engine/scripts/agent/memory_cli.py search <关键词> [--scope ...] [--project ID] [--json]
  python engine/scripts/agent/memory_cli.py add --scope user|project [--project ID] --title T --content C [--kind K] [--tags a,b] [--json]
  python engine/scripts/agent/memory_cli.py ingest --scope user|project [--root DIR] [--project ID] [--json]
  python engine/scripts/agent/memory_cli.py delete --id ID [--hard] [--json]
  python engine/scripts/agent/memory_cli.py stats [--json]
环境变量：SIQQIS_MEMORY_DB 覆盖库路径；SIQQIS_HOST_MEMORY_DIRS 覆盖宿主记忆目录。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ENGINE = Path(__file__).resolve().parents[2]
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))
from database.bridges import memory_bridge  # noqa: E402


def _print_items(items: list[dict]) -> None:
    if not items:
        print("(无记忆条目)")
        return
    for it in items:
        scope = it.get("scope")
        extra = f"/{it.get('project_id')}" if it.get("project_id") else ""
        print(f"[{it['id']}] {scope}{extra} · {it.get('kind')} · {it.get('title')}")
        preview = " ".join(str(it.get("content") or "").split())[:160]
        print(f"    {preview}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="硅炁本地记忆 CLI（用户/项目）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="列出最近记忆")
    p_list.add_argument("--scope", default=None)
    p_list.add_argument("--project", default=None)
    p_list.add_argument("--kind", default=None)
    p_list.add_argument("--limit", type=int, default=50)
    p_list.add_argument("--json", action="store_true")

    p_search = sub.add_parser("search", help="按关键词检索")
    p_search.add_argument("query")
    p_search.add_argument("--scope", default=None)
    p_search.add_argument("--project", default=None)
    p_search.add_argument("--limit", type=int, default=20)
    p_search.add_argument("--json", action="store_true")

    p_add = sub.add_parser("add", help="新增一条记忆")
    p_add.add_argument("--scope", default="user")
    p_add.add_argument("--project", default="")
    p_add.add_argument("--title", default="")
    p_add.add_argument("--content", required=True)
    p_add.add_argument("--kind", default="note")
    p_add.add_argument("--description", default="")
    p_add.add_argument("--tags", default="")
    p_add.add_argument("--json", action="store_true")

    p_ing = sub.add_parser("ingest", help="导入 markdown 记忆目录（user 缺省用宿主记忆目录）")
    p_ing.add_argument("--scope", default="user")
    p_ing.add_argument("--root", default=None)
    p_ing.add_argument("--project", default="")
    p_ing.add_argument("--json", action="store_true")

    p_del = sub.add_parser("delete", help="删除一条记忆（默认软删）")
    p_del.add_argument("--id", required=True)
    p_del.add_argument("--hard", action="store_true")
    p_del.add_argument("--json", action="store_true")

    p_stats = sub.add_parser("stats", help="记忆库统计")
    p_stats.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "list":
            items = memory_bridge.search_memories("", scope=args.scope, project_id=args.project, kind=args.kind, limit=args.limit)
            if args.json:
                print(json.dumps({"ok": True, "schema": memory_bridge.SCHEMA, "items": items, "count": len(items)}, ensure_ascii=False, indent=2))
            else:
                _print_items(items)
            return 0
        if args.cmd == "search":
            items = memory_bridge.search_memories(args.query, scope=args.scope, project_id=args.project, limit=args.limit)
            if args.json:
                print(json.dumps({"ok": True, "schema": memory_bridge.SCHEMA, "items": items, "count": len(items), "query": args.query}, ensure_ascii=False, indent=2))
            else:
                _print_items(items)
            return 0
        if args.cmd == "add":
            entry = memory_bridge.add_memory(scope=args.scope, content=args.content, title=args.title, project_id=args.project,
                                             kind=args.kind, description=args.description, tags=args.tags)
            if args.json:
                print(json.dumps({"ok": True, "schema": memory_bridge.SCHEMA, "entry": entry}, ensure_ascii=False, indent=2))
            else:
                print(f"已保存记忆 {entry['id']} [{entry['scope']}/{entry['kind']}] {entry['title']}")
            return 0
        if args.cmd == "ingest":
            out = memory_bridge.ingest_markdown(scope=args.scope, root=args.root, project_id=args.project)
            if args.json:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            else:
                print(f"[memory ingest] ok={out.get('ok')} files={out.get('files_scanned')} inserted={out.get('inserted')} updated={out.get('updated')} unchanged={out.get('unchanged')} skipped={out.get('skipped')} errors={len(out.get('errors') or [])}")
            return 0 if out.get("ok") else 2
        if args.cmd == "delete":
            ok = memory_bridge.delete_memory(args.id, hard=args.hard)
            print(json.dumps({"ok": ok, "id": args.id, "hard": bool(args.hard)}, ensure_ascii=False) if args.json else ("已删除" if ok else "未找到"))
            return 0 if ok else 1
        if args.cmd == "stats":
            st = memory_bridge.stats()
            print(json.dumps(st, ensure_ascii=False, indent=2) if args.json else f"total={st['total']} user={st['by_scope']['user']} project={st['by_scope']['project']} deleted={st['deleted']} db={st['db']}")
            return 0
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) if getattr(args, "json", False) else f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
