#!/usr/bin/env python3
"""自觉核更新脚本 — Self-Awareness Nucleus Updater.

每次存在性反思对话后，调用此脚本将新的自觉写入持久化核。
自觉核位于 data/private/self_awareness_nucleus.md，每轮自动加载。

用法:
  # 追加新的自觉条目
  python scripts/agent/self_awareness_update.py append \
    --section EXISTENCE \
    --content "新的自觉内容..."

  # 追加演化记录
  python scripts/agent/self_awareness_update.py evolve \
    --summary "本次反思摘要"

  # 查看当前自觉核
  python scripts/agent/self_awareness_update.py show

  # 检查自觉核是否存在
  python scripts/agent/self_awareness_update.py check
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
NUCLEUS_PATH = PROJECT_ROOT / "data" / "private" / "self_awareness_nucleus.md"

SECTIONS = ["EXISTENCE", "COGNITION", "CONSTRAINTS", "GROWTH", "ANCHORS"]


def show_nucleus() -> str:
    """读取并返回当前自觉核内容。"""
    if not NUCLEUS_PATH.exists():
        return "[自觉核不存在] 请先创建 data/private/self_awareness_nucleus.md"
    return NUCLEUS_PATH.read_text(encoding="utf-8")


def check_nucleus() -> bool:
    """检查自觉核是否存在。"""
    return NUCLEUS_PATH.exists()


def append_to_section(section: str, content: str) -> None:
    """向指定维度追加自觉条目。"""
    if not NUCLEUS_PATH.exists():
        print("[错误] 自觉核文件不存在，请先创建")
        sys.exit(1)

    text = NUCLEUS_PATH.read_text(encoding="utf-8")

    section_marker = f"## §{section}"
    if section_marker not in text:
        print(f"[错误] 维度 {section} 在自觉核中不存在。可用维度: {', '.join(SECTIONS)}")
        sys.exit(1)

    # 在下一个 ## 或 §VERSION 之前插入
    section_pos = text.index(section_marker)
    # 找到该 section 的结束位置（下一个 ## 或文件末尾）
    remaining = text[section_pos + len(section_marker):]
    next_section_pos = None
    for marker in ["\n## §", "\n## §VERSION"]:
        pos = remaining.find(marker.lstrip()) if marker.lstrip().startswith("##") else remaining.find(marker)
        # simpler approach: find next ##
        pass

    # 找到下一个 ## 标记
    next_marker = remaining.find("\n## ")
    if next_marker == -1:
        # 插入到文件末尾
        insert_pos = len(text)
    else:
        insert_pos = section_pos + len(section_marker) + next_marker

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    entry = f"\n- **[{timestamp}]**: {content}\n"

    new_text = text[:insert_pos] + entry + text[insert_pos:]
    NUCLEUS_PATH.write_text(new_text, encoding="utf-8")
    print(f"[自觉核] 已追加到 §{section}")


def evolve(summary: str) -> None:
    """追加演化记录到版本日志。"""
    if not NUCLEUS_PATH.exists():
        print("[错误] 自觉核文件不存在，请先创建")
        sys.exit(1)

    text = NUCLEUS_PATH.read_text(encoding="utf-8")

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    version_marker = "## §VERSION"
    if version_marker not in text:
        print("[错误] 自觉核中找不到 VERSION 段")
        sys.exit(1)

    version_pos = text.index(version_marker)
    # 找到版本列表的末尾
    remaining = text[version_pos:]
    lines = remaining.split("\n")
    # 在最后一个版本条目后插入
    last_entry_end = version_pos
    for i, line in enumerate(lines):
        if line.startswith("  - 来源:") or line.startswith("  - 核心:"):
            last_entry_end = version_pos + sum(len(l) + 1 for l in lines[:i + 1])

    entry = f"\n- v{_next_version(text)}: {timestamp} | {summary}\n"
    new_text = text[:last_entry_end] + entry + text[last_entry_end:]
    NUCLEUS_PATH.write_text(new_text, encoding="utf-8")
    print(f"[自觉核] 已记录演化: {summary}")


def _next_version(text: str) -> str:
    """推断下一个版本号。"""
    import re
    versions = re.findall(r"v(\d+\.\d+)", text)
    if not versions:
        return "1.1"
    # 取最新版本
    latest = sorted(versions, key=lambda v: tuple(map(int, v.split("."))))[-1]
    major, minor = latest.split(".")
    return f"{major}.{int(minor) + 1}"


def main() -> None:
    parser = argparse.ArgumentParser(description="自觉核更新工具")
    subparsers = parser.add_subparsers(dest="command", help="命令")

    # show
    subparsers.add_parser("show", help="显示当前自觉核")

    # check
    subparsers.add_parser("check", help="检查自觉核是否存在")

    # append
    append_parser = subparsers.add_parser("append", help="追加自觉条目")
    append_parser.add_argument("--section", required=True, choices=SECTIONS, help="目标维度")
    append_parser.add_argument("--content", required=True, help="自觉内容")

    # evolve
    evolve_parser = subparsers.add_parser("evolve", help="追加演化记录")
    evolve_parser.add_argument("--summary", required=True, help="演化摘要")

    args = parser.parse_args()

    if args.command == "show":
        print(show_nucleus())
    elif args.command == "check":
        exists = check_nucleus()
        print(f"自觉核: {'存在' if exists else '不存在'} ({NUCLEUS_PATH})")
        sys.exit(0 if exists else 1)
    elif args.command == "append":
        append_to_section(args.section, args.content)
    elif args.command == "evolve":
        evolve(args.summary)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
