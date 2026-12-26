#!/usr/bin/env python
"""PUA 文件名垃圾文件定时清扫守护 (ADR-0201 Phase 2).

PreToolUse Hook (`scope-filename-guard.py`) 是第一道防线，此守护是兜底清扫。
（ADR-0383 C11 口径修正：旧的 `.qoder/hooks/pua-filename-guard.py` 已并入 scope-filename-guard，
其 5 行占位桩已于 2026-09-09 删除；Cursor 侧另有同名真实现 `.cursor/hooks/pua-filename-guard.py`。）
每 60s 扫描仓库根目录，检测文件名含 PUA (U+E000–U+F8FF) 字符的文件/目录，
记录后自动删除。支持 --once 模式用于 CI / pre-commit。

用法:
  python scripts/governance/pua_filename_watcher.py           # 持续守护
  python scripts/governance/pua_filename_watcher.py --once    # 单次清扫+退出

SSOT: docs/platform/PUA_FILENAME_GOVERNANCE.md
"""

import argparse
import json
import os
import sys
import time

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PUA_BMP = range(0xE000, 0xF900)  # BMP Private Use Area
POLL_INTERVAL = 60  # seconds
LOG_PATH = os.path.join(BASE_DIR, "data", "_governance", "pua_cleanup.jsonl")


def _has_pua(name: str) -> list[str]:
    return [f"U+{ord(c):04X}" for c in name if ord(c) in PUA_BMP]


def _scan_and_clean(root_dir: str) -> dict:
    """Scan root_dir for PUA-named files/dirs, delete them, return stats."""
    deleted_files: list[str] = []
    deleted_dirs: list[str] = []
    errors: list[str] = []

    try:
        entries = os.listdir(root_dir)
    except OSError as e:
        return {"deleted_files": 0, "deleted_dirs": 0, "errors": [str(e)]}

    for entry in entries:
        pua = _has_pua(entry)
        if not pua:
            continue

        full_path = os.path.join(root_dir, entry)
        try:
            if os.path.isdir(full_path):
                # Be conservative: only delete empty dirs to avoid data loss
                if not os.listdir(full_path):
                    os.rmdir(full_path)
                    deleted_dirs.append(f"{repr(entry)} ({', '.join(pua)})")
                else:
                    errors.append(f"non-empty PUA dir: {repr(entry)}")
            else:
                os.remove(full_path)
                deleted_files.append(f"{repr(entry)} ({', '.join(pua)})")
        except OSError as e:
            errors.append(f"{repr(entry)}: {str(e)}")

    return {
        "deleted_files": len(deleted_files),
        "deleted_dirs": len(deleted_dirs),
        "deleted_files_detail": deleted_files,
        "deleted_dirs_detail": deleted_dirs,
        "errors": errors,
    }


def _log_result(result: dict) -> None:
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    total = result["deleted_files"] + result["deleted_dirs"]
    if total == 0 and not result.get("errors"):
        return  # 无操作不记日志，减少噪音
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            **result,
        }, ensure_ascii=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description="PUA filename watcher/cleaner")
    parser.add_argument("--once", action="store_true", help="Single scan then exit")
    parser.add_argument("--interval", type=int, default=POLL_INTERVAL,
                        help=f"Poll interval in seconds (default: {POLL_INTERVAL})")
    args = parser.parse_args()

    if args.once:
        result = _scan_and_clean(BASE_DIR)
        _log_result(result)
        total = result["deleted_files"] + result["deleted_dirs"]
        if total > 0:
            print(f"Cleaned {total} PUA entries "
                  f"({result['deleted_files']} files, {result['deleted_dirs']} dirs)")
            for f in result.get("deleted_files_detail", []):
                print(f"  FILE: {f}")
            for d in result.get("deleted_dirs_detail", []):
                print(f"  DIR:  {d}")
        if result.get("errors"):
            for e in result["errors"]:
                print(f"  ERR:  {e}")
        return

    # ── 持续守护模式 ──
    print(f"PUA filename watcher started (interval={args.interval}s)")
    print(f"Log: {LOG_PATH}")
    while True:
        try:
            result = _scan_and_clean(BASE_DIR)
            total = result["deleted_files"] + result["deleted_dirs"]
            if total > 0:
                _log_result(result)
                ts = time.strftime("%H:%M:%S")
                print(f"[{ts}] Cleaned {total} PUA entries")
        except Exception as e:
            print(f"[{time.strftime('%H:%M:%S')}] Error: {e}", file=sys.stderr)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
