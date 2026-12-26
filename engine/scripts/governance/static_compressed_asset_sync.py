"""
static_compressed_asset_sync.py — 静态资源预压缩同步工具

问题背景:
  服务器对 CSS/JS 文件配置了 `Cache-Control: immutable`，并预先提供
  `.gz` 压缩版本。若修改源文件后忘记重压缩，浏览器会收到
  旧内容，即使强刷页面也无效（因 `?v=mtime` 参数未变）。

功能:
  1. 扫描配置的目录，找出所有 .gz 比源文件 **旧** 的文件
  2. 自动重压缩（gzip）
  3. touch 源文件 mtime，强制 static_url 生成新 ?v= 参数
  4. 输出 JSON 结果，供 spot_check_auto.py 消费

用法:
  # 检测 + 自动修复（默认）
  python scripts/governance/static_compressed_asset_sync.py

  # 仅检测，不修复
  python scripts/governance/static_compressed_asset_sync.py --dry-run

  # 指定目录
  python scripts/governance/static_compressed_asset_sync.py --dirs "human_review/web_ui/static/css"

  # 只检查指定文件
  python scripts/governance/static_compressed_asset_sync.py --files "a.css,b.css"

  # JSON 输出
  python scripts/governance/static_compressed_asset_sync.py --json

修改约束:
  - 本脚本不改 CSS/JS 源内容，只重压缩 + touch mtime
  - 压缩级别: gzip=9（与原始构建保持一致）
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Windows GBK 链路：输出含 ✓ 等非 GBK 字符会 UnicodeEncodeError 崩（本机 PowerShell 实撞）
# → 与 .qoder/hooks/_guard_runner.py 同款防护：保持流编码 + errors=replace。
for _s in (sys.stdout, sys.stderr):
    try:
        if _s.isatty():
            _s.reconfigure(encoding="utf-8", errors="replace")
        else:
            _s.reconfigure(encoding="gbk", errors="replace")
    except Exception:
        try:
            _s.reconfigure(errors="replace")
        except Exception:
            pass

_ROOT = Path(__file__).resolve().parent.parent.parent

# 默认扫描目录（相对于项目根）
DEFAULT_CSS_DIRS = [
    "human_review/web_ui/static/css",
]
DEFAULT_JS_DIRS: List[str] = []  # 暂不扫 JS，按需开启


def _recompress(src: Path, dry_run: bool) -> Dict[str, Any]:
    """重压缩单个文件，返回操作结果。"""
    result: Dict[str, Any] = {
        "file": str(src.relative_to(_ROOT)),
        "action": "dry_run" if dry_run else "recompressed",
        "gz": None,
        "touched": False,
    }

    if dry_run:
        gz_path = Path(str(src) + ".gz")
        result["gz"] = "would_recompress" if gz_path.exists() else "would_create"
        return result

    # 先 touch 源文件 mtime，让 static_url 生成新 ?v= 参数
    # 必须在重压缩之前 touch：重压缩写入 gz 的系统时间将天然晚于此时刻，
    # 使 gz_mtime >= src_mtime → _is_stale 返回 False，避免下次检测误报。
    now = time.time()
    os.utime(src, (now, now))
    result["touched"] = True

    data = src.read_bytes()

    # gzip
    gz_path = Path(str(src) + ".gz")
    with gzip.open(gz_path, "wb", compresslevel=9) as fout:
        fout.write(data)
    result["gz"] = f"{gz_path.stat().st_size}b"

    return result


def _is_stale(src: Path) -> bool:
    """gz 比源文件旧则视为 stale。"""
    src_mtime = src.stat().st_mtime
    gz = Path(str(src) + ".gz")
    if gz.exists() and gz.stat().st_mtime < src_mtime:
        return True
    return False


def scan_directory(
    directory: Path,
    extensions: Tuple[str, ...] = (".css",),
) -> List[Path]:
    """扫描目录，返回所有 stale 源文件列表。"""
    stale: List[Path] = []
    if not directory.exists():
        return stale
    for path in sorted(directory.rglob("*")):
        if path.suffix not in extensions:
            continue
        if path.suffixes[-2:] in ([".css", ".gz"],):
            continue  # 跳过 compressed 文件本身
        if not Path(str(path) + ".gz").exists():
            continue  # 没有压缩伴侣的文件不处理
        if _is_stale(path):
            stale.append(path)
    return stale


def sync_assets(
    dirs: Optional[List[str]] = None,
    files: Optional[List[str]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """主入口：检测并修复 stale 压缩文件。"""
    target_dirs = dirs or DEFAULT_CSS_DIRS
    stale_paths: List[Path] = []

    if files:
        # 指定文件模式
        for f in files:
            p = _ROOT / f if not Path(f).is_absolute() else Path(f)
            if p.exists() and _is_stale(p):
                stale_paths.append(p)
    else:
        for d in target_dirs:
            dpath = _ROOT / d if not Path(d).is_absolute() else Path(d)
            stale_paths.extend(scan_directory(dpath))

    fixed: List[Dict[str, Any]] = []
    for path in stale_paths:
        fixed.append(_recompress(path, dry_run=dry_run))

    verdict = "pass"
    if stale_paths and dry_run:
        verdict = "warn"  # 发现 stale 但未修复

    return {
        "verdict": verdict,
        "dry_run": dry_run,
        "stale_count": len(stale_paths),
        "fixed": fixed,
        "scanned_dirs": target_dirs,
        "hint": (
            "stale .gz 已自动重压缩并 touch mtime，浏览器下次请求将获取新 ?v= 参数"
            if fixed and not dry_run
            else (
                f"发现 {len(stale_paths)} 个 stale 压缩文件，请运行不加 --dry-run 的脚本修复"
                if dry_run and stale_paths
                else "所有压缩文件已是最新"
            )
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="静态资源预压缩同步工具")
    parser.add_argument(
        "--dirs",
        default="",
        help="逗号分隔的目录路径（相对仓库根），默认扫 human_review/web_ui/static/css",
    )
    parser.add_argument(
        "--files",
        default="",
        help="逗号分隔的文件路径，只处理指定文件",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅检测，不实际重压缩",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="JSON 格式输出",
    )
    args = parser.parse_args()

    dirs = [d.strip() for d in args.dirs.split(",") if d.strip()] if args.dirs else None
    files = [f.strip() for f in args.files.split(",") if f.strip()] if args.files else None

    result = sync_assets(dirs=dirs, files=files, dry_run=args.dry_run)

    if args.json_output:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status = "[DRY-RUN] " if args.dry_run else ""
        stale = result["stale_count"]
        if stale == 0:
            print(f"{status}✓ 所有压缩文件已是最新，无需处理")
        elif args.dry_run:
            print(f"{status}⚠ 发现 {stale} 个 stale 文件:")
            for item in result["fixed"]:
                print(f"  - {item['file']}")
            print("  → 运行不加 --dry-run 的脚本自动修复")
        else:
            print(f"✓ 已重压缩 {stale} 个文件:")
            for item in result["fixed"]:
                print(f"  - {item['file']}  gz={item['gz']}")

    sys.exit(0 if result["verdict"] in ("pass", "warn") else 1)


if __name__ == "__main__":
    main()
