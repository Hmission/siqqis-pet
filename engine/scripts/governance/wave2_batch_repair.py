"""Wave 2 文档治理 — 批量执行脚本。

任务:
  #6  : 为有 frontmatter 但缺少 D-FORMAT:v3 标记的文件补加标记
  #13 : platform/retro_runs/ 1458 篇 status 标记为 archived
  #14 : _templates/ 下模板统一 D-FORMAT:v3

Usage:
  python scripts/governance/wave2_batch_repair.py --dry-run   # 预览
  python scripts/governance/wave2_batch_repair.py --apply     # 执行
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_DOCS = _ROOT / "docs"


def add_dformat_marker(filepath: Path) -> str | None:
    """在 frontmatter 闭合 --- 后插入 <!-- D-FORMAT:v3 --> 注释。"""
    try:
        text = filepath.read_text(encoding="utf-8")
    except Exception:
        return None

    if not text.startswith("---"):
        return None
    if "D-FORMAT" in text[:500]:
        return None

    # 找第二个 ---
    end = text.find("---", 3)
    if end < 0:
        return None

    after_close = text[end + 3 : end + 100].lstrip("\n")
    # 如果紧接着就是 D-FORMAT 注释则跳过
    if "D-FORMAT" in after_close:
        return None

    # 在 --- 后插入
    before = text[: end + 3]
    after = text[end + 3 :]
    new_text = before + "\n\n<!-- D-FORMAT:v3 -->\n" + after.lstrip("\n")

    return new_text


def set_archived_status(filepath: Path) -> str | None:
    """将 frontmatter 中的 status 字段改为 archived。"""
    try:
        text = filepath.read_text(encoding="utf-8")
    except Exception:
        return None

    if not text.startswith("---"):
        return None

    end = text.find("---", 3)
    if end < 0:
        return None

    fm_block = text[3:end]

    # 检查是否已经是 archived
    if re.search(r"^status:\s*['\"]?archived['\"]?\s*$", fm_block, re.MULTILINE | re.IGNORECASE):
        return None

    # 替换 status 字段
    new_fm = re.sub(
        r"^(status:\s*)['\"]?\w+['\"]?\s*$",
        r"\1archived",
        fm_block,
        flags=re.MULTILINE,
    )

    if new_fm == fm_block:
        # status 字段不存在，添加
        new_fm = fm_block.rstrip() + "\nstatus: archived\n"

    new_text = text[:3] + new_fm + text[end:]
    return new_text


def task6_add_dformat(dry_run: bool) -> int:
    """#6: 为有 FM 但无 D-FORMAT 标记的文件补加。"""
    count = 0
    for root, _dirs, files in os.walk(_DOCS):
        for f in files:
            if not f.endswith(".md"):
                continue
            fp = Path(root) / f
            new_text = add_dformat_marker(fp)
            if new_text is None:
                continue
            count += 1
            rel = fp.relative_to(_ROOT)
            if dry_run:
                print(f"  [DRY] {rel}")
            else:
                fp.write_text(new_text, encoding="utf-8")
                print(f"  [OK]  {rel}")
    return count


def task13_archive_retro_runs(dry_run: bool) -> int:
    """#13: retro_runs/ 全部标记 status: archived。"""
    retro_dir = _DOCS / "platform" / "retro_runs"
    if not retro_dir.exists():
        return 0
    count = 0
    for root, _dirs, files in os.walk(retro_dir):
        for f in files:
            if not f.endswith(".md"):
                continue
            fp = Path(root) / f
            new_text = set_archived_status(fp)
            if new_text is None:
                continue
            count += 1
            rel = fp.relative_to(_ROOT)
            if dry_run:
                print(f"  [DRY] {rel}")
            else:
                fp.write_text(new_text, encoding="utf-8")
                print(f"  [OK]  {rel}")
    return count


def task14_templates_dformat(dry_run: bool) -> int:
    """#14: _templates/ 下文件补 D-FORMAT:v3。"""
    tpl_dir = _DOCS / "_templates"
    if not tpl_dir.exists():
        return 0
    count = 0
    for root, _dirs, files in os.walk(tpl_dir):
        for f in files:
            if not f.endswith(".md"):
                continue
            fp = Path(root) / f
            new_text = add_dformat_marker(fp)
            if new_text is None:
                continue
            count += 1
            rel = fp.relative_to(_ROOT)
            if dry_run:
                print(f"  [DRY] {rel}")
            else:
                fp.write_text(new_text, encoding="utf-8")
                print(f"  [OK]  {rel}")
    return count


def main():
    ap = argparse.ArgumentParser(description="Wave 2 batch repair")
    ap.add_argument("--apply", action="store_true", help="实际执行（默认 dry-run）")
    args = ap.parse_args()
    dry_run = not args.apply

    mode = "DRY-RUN" if dry_run else "APPLY"
    print(f"=== Wave 2 批量修复 [{mode}] ===\n")

    print("--- #6: 补 D-FORMAT 标记 ---")
    c6 = task6_add_dformat(dry_run)
    print(f"  共 {c6} 篇\n")

    print("--- #13: retro_runs → archived ---")
    c13 = task13_archive_retro_runs(dry_run)
    print(f"  共 {c13} 篇\n")

    print("--- #14: _templates → D-FORMAT:v3 ---")
    c14 = task14_templates_dformat(dry_run)
    print(f"  共 {c14} 篇\n")

    print(f"=== 合计: {c6 + c13 + c14} 篇 ===")
    if dry_run:
        print("（dry-run 模式，未实际修改。加 --apply 执行）")


if __name__ == "__main__":
    main()
