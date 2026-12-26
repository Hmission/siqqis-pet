"""
记忆强制治理 — pitfalls.json 自动去重 + 过期检查 + 引用路径校验。

用法：
  python scripts/governance/memory_governance.py check     # 检查问题
  python scripts/governance/memory_governance.py fix        # 自动修复（去重+标记过期）
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from datetime import datetime
from pathlib import Path

if sys.stdout.encoding != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
PITFALLS_FILE = BASE_DIR / "data" / "agent_memory" / "pitfalls.json"
EXPIRE_DAYS = 90


def _load() -> dict:
    with open(PITFALLS_FILE, "r", encoding="utf-8") as f:
        raw = json.load(f)
    if isinstance(raw, list):
        return {"pitfalls": raw}
    return raw


def _save(data: dict) -> None:
    pitfalls = data.get("pitfalls", [])
    with open(PITFALLS_FILE, "w", encoding="utf-8") as f:
        json.dump(pitfalls, f, ensure_ascii=False, indent=2)


def check() -> dict:
    """检查 pitfalls：重复/过期/无效引用路径。"""
    data = _load()
    pitfalls = data.get("pitfalls", [])
    issues = []

    # 去重检查（按 title 判断）
    seen_titles: dict[str, int] = {}
    for p in pitfalls:
        title = p.get("title", "")
        if title in seen_titles:
            issues.append({"type": "duplicate", "id": p["id"], "title": title, "dup_of": seen_titles[title]})
        else:
            seen_titles[title] = p["id"]

    # 过期检查
    today = datetime.now()
    for p in pitfalls:
        date_str = p.get("date", "")
        try:
            created = datetime.strptime(date_str, "%Y-%m-%d")
            age_days = (today - created).days
            if age_days > EXPIRE_DAYS:
                issues.append({"type": "expired", "id": p["id"], "title": p.get("title"), "age_days": age_days})
        except (ValueError, TypeError):
            pass

    # 引用路径校验（check 字段中引用的脚本是否存在）
    for p in pitfalls:
        check_cmd = p.get("check", "")
        if "scripts/" in check_cmd:
            # 提取脚本路径
            parts = check_cmd.split()
            for part in parts:
                if part.startswith("scripts/") or "scripts/" in part:
                    script = part.split()[0] if " " in part else part
                    if script.endswith(".py"):
                        full = BASE_DIR / script
                        if not full.exists():
                            issues.append({"type": "dead_ref", "id": p["id"], "ref": script})

    result = {
        "ok": True,
        "total_pitfalls": len(pitfalls),
        "issues_found": len(issues),
        "issues": issues,
    }
    return result


def fix() -> dict:
    """自动修复：去重（保留第一个）+ 标记过期。"""
    data = _load()
    pitfalls = data.get("pitfalls", [])
    original_count = len(pitfalls)

    # 去重
    seen_titles: set[str] = set()
    deduped = []
    removed = 0
    for p in pitfalls:
        title = p.get("title", "")
        if title in seen_titles:
            removed += 1
            continue
        seen_titles.add(title)
        deduped.append(p)

    # 过期标记
    today = datetime.now()
    expired_marked = 0
    for p in deduped:
        date_str = p.get("date", "")
        try:
            created = datetime.strptime(date_str, "%Y-%m-%d")
            if (today - created).days > EXPIRE_DAYS:
                p["expired"] = True
                expired_marked += 1
        except (ValueError, TypeError):
            pass

    data["pitfalls"] = deduped
    data["updated"] = today.strftime("%Y-%m-%d")
    _save(data)

    return {
        "ok": True,
        "original": original_count,
        "after_dedup": len(deduped),
        "removed_duplicates": removed,
        "expired_marked": expired_marked,
    }


def main():
    parser = argparse.ArgumentParser(description="记忆强制治理")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("check", help="检查问题")
    sub.add_parser("fix", help="自动修复")

    args = parser.parse_args()
    if args.command == "check":
        result = check()
    elif args.command == "fix":
        result = fix()
    else:
        parser.print_help()
        sys.exit(1)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
