"""
GOV-W58: 日志轮转脚本

按大小轮转日志，压缩超过 compress_after_days 天的日志，保留最近 max_files 个轮转文件。
配置来自 config/log_rotation.json。

用法：
  python scripts/governance/rotate_logs.py
  python scripts/governance/rotate_logs.py --dry-run
"""

from __future__ import annotations

import argparse
import gzip
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
from utils.storage_roots import get_log_root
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
LOGS_DIR = get_log_root()
CONFIG_PATH = PROJECT_ROOT / "config" / "log_rotation.json"


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        return {"max_size_mb": 10, "max_files": 5, "compress_after_days": 3, "targets": ["logs/*.log", "logs/*.jsonl"]}
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"max_size_mb": 10, "max_files": 5, "compress_after_days": 3, "targets": ["logs/*.log", "logs/*.jsonl"]}


def main() -> int:
    parser = argparse.ArgumentParser(description="日志轮转")
    parser.add_argument("--dry-run", action="store_true", help="仅打印报告，不实际执行")
    args = parser.parse_args()

    config = load_config()
    max_size_mb = config.get("max_size_mb", 10)
    max_files = config.get("max_files", 5)
    compress_after_days = config.get("compress_after_days", 3)
    max_size_bytes = max_size_mb * 1024 * 1024
    compress_cutoff = datetime.now(timezone.utc) - timedelta(days=compress_after_days)

    if not LOGS_DIR.exists():
        print("logs/ 目录不存在，跳过轮转")
        return 0

    files: list[Path] = []
    for pattern in config.get("targets", ["logs/*.log", "logs/*.jsonl"]):
        suffix = pattern.split("/")[-1] if "/" in pattern else pattern
        if suffix.startswith("*"):
            ext = suffix[1:]
            files.extend(LOGS_DIR.glob(f"*{ext}"))
        else:
            files.extend(LOGS_DIR.glob(suffix))
    files = list(dict.fromkeys(files))

    rotated = 0
    compressed = 0

    for f in files:
        if not f.is_file():
            continue
        stat = f.stat()
        mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)

        # 1. 按大小轮转：超过 max_size_mb 则轮转
        if stat.st_size > max_size_bytes and not args.dry_run:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            dest = f.parent / f"{f.stem}_{ts}{f.suffix}"
            try:
                shutil.move(str(f), str(dest))
                rotated += 1
                print(f"  轮转: {f.name} -> {dest.name}")
            except OSError as e:
                print(f"  ⚠️ 轮转失败 {f}: {e}", file=sys.stderr)

        # 2. 压缩超过 compress_after_days 的 .log.* 或 .jsonl.* 轮转文件
        if f.suffix in (".log", ".jsonl") and "_" in f.stem and mtime < compress_cutoff:
            gz_path = f.with_suffix(f.suffix + ".gz")
            if not gz_path.exists() and not args.dry_run:
                try:
                    with open(f, "rb") as src, gzip.open(gz_path, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    f.unlink()
                    compressed += 1
                    print(f"  压缩: {f.name} -> {gz_path.name}")
                except OSError as e:
                    print(f"  ⚠️ 压缩失败 {f}: {e}", file=sys.stderr)

    # 3. ADR-0351: per-service 分组保留最近 max_files 个轮转文件
    # 之前逻辑将所有 .log 混在一个池子 → 22服务×2文件=44个中只保留5个 → 误删 39 个服务日志
    # 修复: 按服务前缀分组（从文件 stem 提取），每组独立保留 max_files 个
    # 服务前缀提取规则:
    #   admin_server_stdout.log         → service=admin_server
    #   api_config_server_stderr.log    → service=api_config_server
    #   execution_worker_onetake-...-w0_stderr.log → service=execution_worker_onetake-...-w0
    #   无法识别的文件归入 _ungrouped
    protected = {"main.log", "main.jsonl", "error.log", "watchdog.log", "runtime_gate.jsonl", "audit_agents.jsonl"}
    import re
    _svc_pattern = re.compile(r"^(.+?)_(stdout|stderr)$")
    groups: dict[str, list[Path]] = {}
    for ext in [".log", ".jsonl"]:
        candidates = sorted(LOGS_DIR.glob(f"*{ext}"), key=lambda p: p.stat().st_mtime, reverse=True)
        gz_candidates = sorted(LOGS_DIR.glob(f"*{ext}.gz"), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in candidates + gz_candidates:
            if p.name in protected:
                continue
            stem = p.stem
            # strip .log.gz double suffix
            if stem.endswith(ext.lstrip('.')):
                stem = stem[:-len(ext.lstrip('.'))]
            m = _svc_pattern.match(stem)
            svc = m.group(1) if m else "_ungrouped"
            groups.setdefault(svc, []).append(p)
    # Per-group: keep max_files most recent
    removed_count = 0
    for svc, svc_files in sorted(groups.items()):
        to_remove = svc_files[max_files:]
        for p in to_remove:
            if not args.dry_run:
                try:
                    p.unlink()
                    removed_count += 1
                    print(f"  删除旧轮转 [{svc}]: {p.name}")
                except OSError:
                    pass

    print("=" * 60)
    print("日志轮转报告")
    print("=" * 60)
    print(f"配置: max_size_mb={max_size_mb}, max_files={max_files}, compress_after_days={compress_after_days}")
    print(f"轮转文件数: {rotated}")
    print(f"压缩文件数: {compressed}")
    print("=" * 60)

    return 0


if __name__ == "__main__":
    sys.exit(main())
