"""Wave 2 #7: ADR 文件命名统一 kebab-case → UPPER_SNAKE_CASE。

转换规则:
  ADR-0001-argon2id-password-hash.md  →  ADR-0001_ARGON2ID_PASSWORD_HASH.md
  ADR-0007.1-code-facts-extractor.md  →  ADR-0007.1_CODE_FACTS_EXTRACTOR.md

同时更新全仓 .md 文件中的交叉引用。

Usage:
  python scripts/governance/wave2_adr_rename.py            # dry-run
  python scripts/governance/wave2_adr_rename.py --apply    # 执行
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_DOCS = _ROOT / "docs"
_ADR_DIR = _DOCS / "adr"

# ADR 文件名正则: ADR-XXXX(-YYY)-desc.md
_ADR_RE = re.compile(r"^(ADR-\d+(?:\.\d+)?)-(.+)\.md$")


def kebab_to_upper_snake(s: str) -> str:
    """kebab-case → UPPER_SNAKE_CASE，保留数字和点号。"""
    # 将 - 替换为 _，全部大写
    return s.replace("-", "_").upper()


def build_rename_map() -> dict[str, str]:
    """返回 {旧文件名: 新文件名} 映射。"""
    if not _ADR_DIR.exists():
        return {}
    mapping = {}
    for f in sorted(_ADR_DIR.iterdir()):
        if not f.is_file() or not f.name.endswith(".md"):
            continue
        m = _ADR_RE.match(f.name)
        if not m:
            continue
        prefix = m.group(1)  # ADR-XXXX 或 ADR-XXXX.Y
        desc = m.group(2)    # kebab-case 描述
        new_desc = kebab_to_upper_snake(desc)
        new_name = f"{prefix}_{new_desc}.md"
        if new_name != f.name:
            mapping[f.name] = new_name
    return mapping


def update_references(rename_map: dict[str, str], dry_run: bool) -> int:
    """更新全仓 .md 文件中的 ADR 交叉引用。"""
    # 构建旧名→新名的替换对（不含扩展名，用于匹配链接中的引用）
    replacements = {}
    for old, new in rename_map.items():
        old_stem = old[:-3]  # 去掉 .md
        new_stem = new[:-3]
        replacements[old_stem] = new_stem

    changed_files = 0
    # 扫描全仓 .md
    scan_dirs = [_DOCS, _ROOT / "config", _ROOT / ".cursor" / "skills"]
    for scan_dir in scan_dirs:
        if not scan_dir.exists():
            continue
        for root, _dirs, files in os.walk(scan_dir):
            for f in files:
                if not f.endswith(".md"):
                    continue
                fp = Path(root) / f
                try:
                    text = fp.read_text(encoding="utf-8")
                except Exception:
                    continue

                new_text = text
                for old_stem, new_stem in replacements.items():
                    new_text = new_text.replace(old_stem, new_stem)

                if new_text != text:
                    changed_files += 1
                    rel = fp.relative_to(_ROOT)
                    if dry_run:
                        print(f"  [DRY] ref update: {rel}")
                    else:
                        fp.write_text(new_text, encoding="utf-8")
                        print(f"  [OK]  ref update: {rel}")
    return changed_files


def rename_files(rename_map: dict[str, str], dry_run: bool) -> int:
    """执行 ADR 文件重命名。"""
    count = 0
    for old, new in sorted(rename_map.items()):
        old_path = _ADR_DIR / old
        new_path = _ADR_DIR / new
        count += 1
        if dry_run:
            print(f"  [DRY] {old} → {new}")
        else:
            old_path.rename(new_path)
            print(f"  [OK]  {old} → {new}")
    return count


def main():
    ap = argparse.ArgumentParser(description="Wave 2 ADR rename")
    ap.add_argument("--apply", action="store_true", help="实际执行（默认 dry-run）")
    args = ap.parse_args()
    dry_run = not args.apply

    mode = "DRY-RUN" if dry_run else "APPLY"
    print(f"=== Wave 2 #7: ADR 命名统一 [{mode}] ===\n")

    rename_map = build_rename_map()
    print(f"待重命名 ADR 文件: {len(rename_map)}\n")

    if not rename_map:
        print("无需重命名。")
        return

    # 先更新引用（文件还没改名时，引用旧名还在文中）
    print("--- 更新交叉引用 ---")
    ref_count = update_references(rename_map, dry_run)
    print(f"  共 {ref_count} 个文件中的引用已更新\n")

    # 再重命名文件
    print("--- 重命名文件 ---")
    file_count = rename_files(rename_map, dry_run)
    print(f"  共 {file_count} 个文件已重命名\n")

    if dry_run:
        print("（dry-run 模式，未实际修改。加 --apply 执行）")


if __name__ == "__main__":
    main()
