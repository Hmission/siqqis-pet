"""
SIQQIS_CORE-IND-6: Cursor 配置同步脚本

功能：
  init    — 从 siqqis_core/cursor_defaults/ 初始化 .cursor/ 配置
  diff    — 对比当前 .cursor/ 与 SIQQIS_CORE 默认的差异
  update  — SIQQIS_CORE 默认有更新时合并到 .cursor/（保留业务覆盖）
  check   — 检查 skill 完整性（SIQQIS_CORE-IND-7）

用法：
  python siqqis_core/src/siqqis_core/scripts/sync_cursor_config.py init [--dry-run]
  python siqqis_core/src/siqqis_core/scripts/sync_cursor_config.py diff
  python siqqis_core/src/siqqis_core/scripts/sync_cursor_config.py update [--dry-run]
  python siqqis_core/src/siqqis_core/scripts/sync_cursor_config.py check
"""

from __future__ import annotations
import argparse
import filecmp
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
DEFAULTS_DIR = ROOT / "siqqis_core" / "cursor_defaults"
CURSOR_DIR = ROOT / ".cursor"


def _list_files(base: Path, suffix: str = "") -> dict[str, Path]:
    """递归列出目录下所有文件，返回 {相对路径: 绝对路径}"""
    result = {}
    if not base.exists():
        return result
    for p in base.rglob("*"):
        if p.is_file() and (not suffix or p.suffix == suffix):
            result[str(p.relative_to(base))] = p
    return result


def cmd_init(dry_run: bool = False):
    """从 SIQQIS_CORE defaults 初始化 .cursor/ 配置"""
    print(f"[sync] init: {DEFAULTS_DIR} → {CURSOR_DIR}")
    copied = 0
    for sub in ["rules", "skills"]:
        src_dir = DEFAULTS_DIR / sub
        dst_dir = CURSOR_DIR / sub
        src_files = _list_files(src_dir)
        for rel, src in src_files.items():
            dst = dst_dir / rel
            if dst.exists():
                print(f"  [skip] {sub}/{rel} (already exists)")
                continue
            if dry_run:
                print(f"  [dry-run] would copy: {sub}/{rel}")
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                print(f"  [copy] {sub}/{rel}")
            copied += 1
    print(f"[sync] init done: {copied} files {'would be ' if dry_run else ''}copied")


def cmd_diff():
    """对比 SIQQIS_CORE defaults 与当前 .cursor/ 的差异"""
    print(f"[sync] diff: comparing {DEFAULTS_DIR} vs {CURSOR_DIR}")
    diffs = 0
    for sub in ["rules", "skills"]:
        src_dir = DEFAULTS_DIR / sub
        dst_dir = CURSOR_DIR / sub
        src_files = _list_files(src_dir)
        dst_files = _list_files(dst_dir)

        for rel, src in src_files.items():
            dst = dst_dir / rel
            if not dst.exists():
                print(f"  [missing] {sub}/{rel} — in defaults but not in .cursor/")
                diffs += 1
            elif not filecmp.cmp(src, dst, shallow=False):
                print(f"  [modified] {sub}/{rel} — differs from default")
                diffs += 1

        for rel in dst_files:
            if rel not in src_files:
                print(f"  [business] {sub}/{rel} — not in defaults (business-specific)")

    print(f"[sync] diff done: {diffs} differences found")


def cmd_update(dry_run: bool = False):
    """更新 .cursor/ 中的 SIQQIS_CORE 默认文件（保留业务覆盖）"""
    print(f"[sync] update: applying SIQQIS_CORE defaults")
    updated = 0
    for sub in ["rules", "skills"]:
        src_dir = DEFAULTS_DIR / sub
        dst_dir = CURSOR_DIR / sub
        src_files = _list_files(src_dir)

        for rel, src in src_files.items():
            dst = dst_dir / rel
            if dst.exists() and filecmp.cmp(src, dst, shallow=False):
                continue
            if dry_run:
                action = "create" if not dst.exists() else "update"
                print(f"  [dry-run] would {action}: {sub}/{rel}")
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                action = "created" if not dst.exists() else "updated"
                print(f"  [{action}] {sub}/{rel}")
            updated += 1

    print(f"[sync] update done: {updated} files {'would be ' if dry_run else ''}updated")


def cmd_check():
    """SIQQIS_CORE-IND-7: 检查 .cursor/skills/ 完整性，自动恢复缺失的技能"""
    print(f"[sync] check: verifying skill integrity")
    src_dir = DEFAULTS_DIR / "skills"
    dst_dir = CURSOR_DIR / "skills"
    missing = []

    src_skills = _list_files(src_dir)
    for rel, src in src_skills.items():
        dst = dst_dir / rel
        if not dst.exists():
            missing.append(rel)

    if not missing:
        print("[sync] check: all skills intact")
        return

    print(f"[sync] check: {len(missing)} missing files, restoring...")
    for rel in missing:
        src = src_dir / rel
        dst = dst_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        print(f"  [restored] skills/{rel}")
    print(f"[sync] check done: {len(missing)} files restored")


def main():
    parser = argparse.ArgumentParser(description="SIQQIS_CORE Cursor Config Sync")
    parser.add_argument("command", choices=["init", "diff", "update", "check"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.command == "init":
        cmd_init(dry_run=args.dry_run)
    elif args.command == "diff":
        cmd_diff()
    elif args.command == "update":
        cmd_update(dry_run=args.dry_run)
    elif args.command == "check":
        cmd_check()


if __name__ == "__main__":
    main()
