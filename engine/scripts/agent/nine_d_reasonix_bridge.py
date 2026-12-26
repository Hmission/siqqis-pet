#!/usr/bin/env python
"""Reasonix ↔ 9D 记忆桥接 (P1 · SIQQIS_CORE 全量植入方案).

用途:
  inject  <task_hint>                 -> 输出 9D 上下文注入文本（供 UserPromptSubmit hook / memory-bridge skill 使用）
  search  <query>                     -> 9D 语义搜索（桥接 Reasonix memory search）
  persist <title> "<content>" [--category X] [--dimension D] [--keywords K]
                                      -> 写 9D 记忆（Reasonix 收尾/决策持久化）
  stats                               -> 9D 记忆统计

设计原则 (ADR-0249 同规):
  - 写前先 search 查冲突，避免新旧矛盾并存
  - Reasonix memory（remember/memory 工具）与 9D 总线双轨并存，本桥接只做语义映射
  - get_context_injection 无 task_hint 返回空串（漏斗原则，不浪费上下文）
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from scripts.agent import nine_d_memory_api as m9
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def cmd_inject(task_hint: str) -> None:
    text = m9.get_context_injection(task_hint=task_hint, max_tokens=600, max_items=8)
    if text:
        print("\n[9D 记忆注入]\n" + text)


def cmd_search(query: str) -> None:
    results = m9.search_memory(query=query, limit=8) or []
    for r in results:
        mid = r.get("mem_id") or r.get("id") or "?"
        title = r.get("title") or "?"
        dim = r.get("dimension") or r.get("category") or ""
        print(f"- [{mid}] ({dim}) {title}")


def cmd_persist(title: str, content: str, category: str, dimension: str, keywords: str) -> None:
    # 冲突检查：标题相似记忆先列出（ADR-0249）
    dup = m9.search_memory(query=title, limit=3) or []
    if dup:
        print(f"[桥接] 发现相似记忆 {len(dup)} 条，新写入将与其并存（可在 content 中声明 supersedes）:")
        for r in dup:
            print(f"  - {(r.get('title') or '?')[:60]}")
    rec = m9.create_memory(
        title=title,
        content=content,
        category=category or "",
        dimension=dimension or "",
        keywords=keywords or "",
        scope="workspace",
        sync_to_qoder=True,
    )
    print(f"[桥接] 已写入 9D: {rec.get('mem_id')} | {title}")


def cmd_stats() -> None:
    st = m9.get_stats() or {}
    print(json.dumps(st, ensure_ascii=False, indent=2)[:800])


def main() -> int:
    ap = argparse.ArgumentParser(description="Reasonix ↔ 9D 记忆桥接")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("inject", help="输出 9D 上下文注入文本")
    p1.add_argument("task_hint", nargs="?", default="")
    p2 = sub.add_parser("search", help="9D 语义搜索")
    p2.add_argument("query")
    p3 = sub.add_parser("persist", help="写 9D 记忆")
    p3.add_argument("title")
    p3.add_argument("content")
    p3.add_argument("--category", default="")
    p3.add_argument("--dimension", default="")
    p3.add_argument("--keywords", default="")
    p4 = sub.add_parser("stats")
    args = ap.parse_args()
    if args.cmd == "inject":
        cmd_inject(args.task_hint)
    elif args.cmd == "search":
        cmd_search(args.query)
    elif args.cmd == "persist":
        cmd_persist(args.title, args.content, args.category, args.dimension, args.keywords)
    elif args.cmd == "stats":
        cmd_stats()
    return 0


if __name__ == "__main__":
    sys.exit(main())
