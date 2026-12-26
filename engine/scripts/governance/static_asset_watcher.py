#!/usr/bin/env python3
"""静态资源预压缩守护进程 — 硬拦截 .gz 过期风险

监听以下目录的 .js/.css/.mjs 文件，
当源码 mtime > .gz mtime 时自动精准压缩（字节级比对防重复写入）：
  - human_review/web_ui/static/  （主目录）
  - editing_center/static/       （编辑中心，--extra-dir 可追加更多）

设计原则:
- 零外部依赖（纯 stdlib）
- 2 秒轮询间隔，CPU 开销 <0.1%
- 字节级比对：内容不变不写入
- 日志输出到 stdout + logs/governance.log

用法:
    # 前台运行（调试）
    python scripts/governance/static_asset_watcher.py

    # 后台运行（生产）
    pythonw scripts/governance/static_asset_watcher.py &

    # 单次扫描（不循环，适合 CI）
    python scripts/governance/static_asset_watcher.py --once

    # 自定义间隔
    python scripts/governance/static_asset_watcher.py --interval 5

    # 追加额外目录
    python scripts/governance/static_asset_watcher.py --extra-dir path/to/other/static
"""

import gzip
import logging
import os
import sys
import time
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

# 项目根目录
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# 默认监控目录列表（主目录 + 编辑中心）
_DEFAULT_WATCH_DIRS = [
    BASE_DIR / "human_review" / "web_ui" / "static",
    BASE_DIR / "editing_center" / "static",
]

# 受控文件后缀
_STATIC_EXTENSIONS = frozenset({".js", ".css", ".mjs"})

# 压缩参数
_GZIP_COMPRESSLEVEL = 6

# 轮询间隔（秒）
_DEFAULT_INTERVAL = 2

# Windows 创建进程标志
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# 日志配置
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [static_watcher] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(BASE_DIR / "logs" / "governance.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)


def _compress_if_stale(src_path: Path) -> tuple[bool, str]:
    """检查单个文件是否过期，若过期则精准压缩 .gz。

    返回 (was_compressed, reason)。
    """
    if not src_path.is_file():
        return False, "not_found"

    try:
        src_mtime = src_path.stat().st_mtime
    except OSError:
        return False, "stat_error"

    gz_path = Path(str(src_path) + ".gz")

    # 检查 .gz 是否过期
    gz_stale = False
    if not gz_path.is_file():
        gz_stale = True
    else:
        try:
            gz_mtime = gz_path.stat().st_mtime
            if src_mtime > gz_mtime:
                gz_stale = True
        except OSError:
            gz_stale = True

    if not gz_stale:
        return False, "fresh"

    # 读取源码
    try:
        data = src_path.read_bytes()
    except OSError as e:
        return False, f"read_error: {e}"

    compressed = False

    # gzip 压缩
    new_gz_data = gzip.compress(data, compresslevel=_GZIP_COMPRESSLEVEL)
    if not (gz_path.is_file() and gz_path.read_bytes() == new_gz_data):
        gz_path.write_bytes(new_gz_data)
        compressed = True

    reason = "compressed" if compressed else "byte_identical"
    return compressed, reason


def scan_once(watch_dirs: list[Path] | None = None) -> int:
    """扫描一次所有监控目录，返回压缩的文件数。"""
    dirs = watch_dirs or _DEFAULT_WATCH_DIRS
    compressed_count = 0

    for static_dir in dirs:
        if not static_dir.is_dir():
            continue

        for ext in _STATIC_EXTENSIONS:
            for src_path in static_dir.rglob(f"*{ext}"):
                was_compressed, reason = _compress_if_stale(src_path)
                if was_compressed:
                    compressed_count += 1
                    rel = src_path.relative_to(BASE_DIR)
                    logger.info(f"✅ auto-compressed: {rel}")
                elif reason not in ("fresh", "not_found", "stat_error", "read_error", "byte_identical"):
                    logger.warning(f"⚠️ {src_path.relative_to(BASE_DIR)}: {reason}")

    return compressed_count


def watch_loop(watch_dirs: list[Path], interval: float = _DEFAULT_INTERVAL):
    """主循环：每 interval 秒扫描一次。"""
    active_dirs = [d for d in watch_dirs if d.is_dir()]
    logger.info(f"🔍 static_asset_watcher started (interval={interval}s)")
    for d in active_dirs:
        logger.info(f"   Watching: *.js, *.css, *.mjs under {d}")
    skipped = [d for d in watch_dirs if not d.is_dir()]
    for d in skipped:
        logger.info(f"   Skipped (not found): {d}")

    # 首次启动立即扫描一次
    initial = scan_once(watch_dirs)
    if initial:
        logger.info(f"📦 Initial scan: compressed {initial} stale files")

    try:
        while True:
            time.sleep(interval)
            compressed = scan_once(watch_dirs)
            if compressed:
                logger.info(f"📦 Auto-compressed {compressed} stale file(s)")
    except KeyboardInterrupt:
        logger.info("🛑 static_asset_watcher stopped (KeyboardInterrupt)")
    except Exception as e:
        logger.error(f"💥 static_asset_watcher crashed: {e}")
        raise


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Static asset precompress watcher")
    parser.add_argument("--once", action="store_true", help="Scan once and exit (for CI)")
    parser.add_argument("--interval", type=float, default=_DEFAULT_INTERVAL, help=f"Poll interval in seconds (default: {_DEFAULT_INTERVAL})")
    parser.add_argument("--extra-dir", action="append", default=[], dest="extra_dirs",
                        help="Additional directory to watch (relative to project root, repeatable)")
    args = parser.parse_args()

    # 构建监控目录列表：默认目录 + --extra-dir
    watch_dirs = list(_DEFAULT_WATCH_DIRS)
    for extra in args.extra_dirs:
        extra_path = Path(extra)
        if not extra_path.is_absolute():
            extra_path = BASE_DIR / extra_path
        if extra_path not in watch_dirs:
            watch_dirs.append(extra_path)

    if args.once:
        compressed = scan_once(watch_dirs)
        logger.info(f"📦 Single scan: compressed {compressed} stale file(s)")
        sys.exit(0)
    else:
        watch_loop(watch_dirs, args.interval)


if __name__ == "__main__":
    main()
