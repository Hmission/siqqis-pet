"""
E5: 异常模式匹配器 — 接收错误文本，匹配已知模式并返回预案。
用法：
  python scripts/agent/exception_handler.py --error "FileNotFoundError: data/xxx.json"
  python scripts/agent/exception_handler.py --check-new "SomeNewError: ..."
  python scripts/agent/exception_handler.py --list
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent.parent
PATTERNS_FILE = _BASE / "config" / "exception_patterns.json"


def _load_patterns() -> list[dict]:
    """加载异常模式注册表。"""
    if not PATTERNS_FILE.exists():
        return []
    try:
        data = json.loads(PATTERNS_FILE.read_text(encoding="utf-8"))
        return data.get("patterns", [])
    except (json.JSONDecodeError, OSError):
        return []


def match_error(error_text: str) -> list[dict]:
    """匹配错误文本，返回所有命中的模式（含预案）。"""
    patterns = _load_patterns()
    matches = []
    for p in patterns:
        try:
            if re.search(p["trigger_regex"], error_text, re.IGNORECASE):
                matches.append(
                    {
                        "pattern_id": p["id"],
                        "severity": p["severity"],
                        "category": p["category"],
                        "auto_action": p["auto_action"],
                        "escalation_after_retries": p.get("escalation_after_retries", 1),
                    }
                )
        except re.error:
            continue
    return matches


def check_new_pattern(error_text: str) -> dict:
    """检查是否为新的未知异常模式。"""
    matches = match_error(error_text)
    if matches:
        return {"is_new": False, "matched": matches[0]["pattern_id"]}
    # 提取错误类型名
    error_type = "unknown"
    for line in error_text.splitlines():
        line = line.strip()
        if "Error" in line or "Exception" in line:
            parts = line.split(":")
            if parts:
                error_type = parts[0].strip()
            break
    return {
        "is_new": True,
        "error_type": error_type,
        "suggestion": f"建议将 '{error_type}' 录入 config/exception_patterns.json",
    }


def main():
    parser = argparse.ArgumentParser(description="异常模式匹配器")
    parser.add_argument("--error", help="要匹配的错误文本")
    parser.add_argument("--check-new", dest="check_new", help="检查是否为新模式")
    parser.add_argument("--list", action="store_true", help="列出所有已注册模式")
    args = parser.parse_args()

    if args.list:
        patterns = _load_patterns()
        for p in patterns:
            print(f"  {p['id']:25s} | {p['severity']:8s} | {p['category']:12s} | {p['trigger_regex']}")
    elif args.error:
        result = match_error(args.error)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.check_new:
        result = check_new_pattern(args.check_new)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
