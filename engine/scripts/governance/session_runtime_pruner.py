#!/usr/bin/env python3
"""session_runtime_pruner.py — session_runtime 目录清理工具

清理 data/session_runtime/ 下的过期会话目录：
  · 默认保留最近 7 天的会话（--days 可调）
  · 检查 session_anchor.json / intended_stage.json 时间戳
  · 无时间戳文件按目录 mtime 判断
  · dry-run 模式预览不删除

用法：
    python scripts/governance/session_runtime_pruner.py              # dry-run
    python scripts/governance/session_runtime_pruner.py --apply      # 真正删除
    python scripts/governance/session_runtime_pruner.py --days 3     # 保留 3 天
    python scripts/governance/session_runtime_pruner.py --keep-active  # 跳过有声明的

退出码：
    0  清理完成
    1  参数错误 / 执行异常
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path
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

ROOT = Path(__file__).resolve().parents[2]
_SESSION_RUNTIME = ROOT / "data" / "session_runtime"

_NOW = dt.datetime.now(dt.timezone.utc)


def _parse_iso(ts_str: str) -> dt.datetime | None:
    """解析 ISO 时间戳，失败返回 None。"""
    if not ts_str:
        return None
    try:
        return dt.datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def _session_age_days(session_dir: Path) -> float:
    """计算会话目录的年龄（天），取最新时间戳文件。"""
    latest: dt.datetime | None = None

    # 检查 session_anchor.json
    anchor_file = session_dir / "session_anchor.json"
    if anchor_file.exists():
        try:
            with open(anchor_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            ts = _parse_iso(data.get("created_at", "") or data.get("ts", ""))
            if ts and (latest is None or ts > latest):
                latest = ts
        except (json.JSONDecodeError, OSError):
            pass

    # 检查 intended_stage.json
    stage_file = session_dir / "intended_stage.json"
    if stage_file.exists():
        try:
            with open(stage_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            ts = _parse_iso(data.get("ts", ""))
            if ts and (latest is None or ts > latest):
                latest = ts
        except (json.JSONDecodeError, OSError):
            pass

    # 无时间戳 → 用目录 mtime
    if latest is None:
        try:
            mtime = session_dir.stat().st_mtime
            latest = dt.datetime.fromtimestamp(mtime, tz=dt.timezone.utc)
        except OSError:
            return 999.0  # 无法读取 → 视为很旧

    return (_NOW - latest).total_seconds() / 86400.0


def _has_active_declaration(session_dir: Path) -> bool:
    """检查是否有未过期的声明文件。"""
    stage_file = session_dir / "intended_stage.json"
    if not stage_file.exists():
        return False
    try:
        with open(stage_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        expires = _parse_iso(data.get("expires_at", ""))
        if expires and expires > _NOW:
            return True
        # 无 expires_at → 按 ts + TTL 估算
        ts = _parse_iso(data.get("ts", ""))
        if ts and (_NOW - ts).total_seconds() < 7200:  # 2h TTL
            return True
    except (json.JSONDecodeError, OSError):
        pass
    return False


def _count_files(session_dir: Path) -> int:
    """统计目录内文件数。"""
    count = 0
    try:
        for _ in session_dir.rglob("*"):
            if _.is_file():
                count += 1
    except OSError:
        pass
    return count


def main() -> int:
    parser = argparse.ArgumentParser(
        description="session_runtime 目录清理 · 防 90+ 目录膨胀",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=7,
        help="保留最近 N 天的会话（默认 7）",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="真正删除（默认 dry-run）",
    )
    parser.add_argument(
        "--keep-active",
        action="store_true",
        help="跳过有未过期声明的会话",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="输出详细信息",
    )
    args = parser.parse_args()

    if not _SESSION_RUNTIME.exists():
        print(f"[pruner] session_runtime 目录不存在: {_SESSION_RUNTIME}")
        return 0

    all_sessions = [d for d in _SESSION_RUNTIME.iterdir() if d.is_dir()]
    total = len(all_sessions)
    stale: list[tuple[Path, float, bool]] = []  # (path, age_days, has_active)

    for session_dir in sorted(all_sessions):
        age = _session_age_days(session_dir)
        has_active = _has_active_declaration(session_dir)
        if age >= args.days:
            stale.append((session_dir, age, has_active))

    # 排序：最旧在前
    stale.sort(key=lambda x: -x[1])

    print(f"[session_runtime_pruner] 扫描完成")
    print(f"  总目录数: {total}")
    print(f"  超过 {args.days} 天: {len(stale)}")
    print(f"  保留: {total - len(stale)}")
    print()

    to_delete: list[Path] = []
    skipped_active = 0

    for session_dir, age, has_active in stale:
        should_skip = args.keep_active and has_active
        file_count = _count_files(session_dir)
        status = "🔒 ACTIVE" if has_active else "🗑 STALE"
        skip_mark = " (跳过)" if should_skip else ""

        if args.verbose or not should_skip:
            print(
                f"  [{status}] {session_dir.name}  "
                f"age={age:.1f}d  files={file_count}{skip_mark}"
            )

        if should_skip:
            skipped_active += 1
        else:
            to_delete.append(session_dir)

    print()
    print(f"  将删除: {len(to_delete)} 目录")
    if skipped_active:
        print(f"  跳过(活跃): {skipped_active}")

    if not args.apply:
        print()
        print("[dry-run] 使用 --apply 执行真正删除")
        return 0

    # 真正删除
    deleted = 0
    freed_bytes = 0
    for session_dir in to_delete:
        try:
            # 计算大小
            for f in session_dir.rglob("*"):
                if f.is_file():
                    freed_bytes += f.stat().st_size
            shutil.rmtree(session_dir)
            deleted += 1
            if args.verbose:
                print(f"  ✓ 已删除: {session_dir.name}")
        except OSError as exc:
            print(f"  ✗ 删除失败: {session_dir.name} — {exc}")

    freed_mb = freed_bytes / (1024 * 1024)
    print()
    print(f"[完成] 删除 {deleted}/{len(to_delete)} 目录 · 释放 {freed_mb:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
