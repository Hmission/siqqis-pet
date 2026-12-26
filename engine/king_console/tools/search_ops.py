"""
代码搜索工具 — ripgrep 文本搜索 + glob 文件名匹配。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

from .sandbox import BASE_DIR

MAX_RESULTS = 50
TIMEOUT_SECONDS = 15


def grep_search(pattern: str, glob_filter: str = "", max_results: int = MAX_RESULTS) -> Dict[str, Any]:
    """使用 ripgrep 搜索代码。支持正则。

    Args:
        pattern: 搜索模式（支持正则）
        glob_filter: 文件名过滤（如 "*.py"、"*.ts"）
        max_results: 最大返回条目数
    """
    if not pattern or not pattern.strip():
        return {"ok": False, "error": "搜索模式不能为空"}

    cmd = ["rg", "--no-heading", "--line-number", "--color=never",
           "--max-count=5",  # 每文件最多5条
           f"--max-filesize=1M"]

    if glob_filter:
        cmd.extend(["--glob", glob_filter])

    # 排除无关目录
    for skip in [".git", "node_modules", "__pycache__", ".cache", "data/video_tasks"]:
        cmd.extend(["--glob", f"!{skip}"])

    cmd.append(pattern)

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
            cwd=str(BASE_DIR), encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        lines = result.stdout.strip().splitlines()
        total = len(lines)
        lines = lines[:max_results]

        matches = []
        for line in lines:
            parts = line.split(":", 2)
            if len(parts) >= 3:
                matches.append({"file": parts[0], "line": parts[1], "text": parts[2].strip()})
            else:
                matches.append({"raw": line})

        return {
            "ok": True,
            "pattern": pattern,
            "total_matches": total,
            "shown": len(matches),
            "matches": matches,
        }
    except FileNotFoundError:
        # rg 不可用，降级到 Python 内置搜索
        return _fallback_search(pattern, glob_filter, max_results)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"搜索超时（>{TIMEOUT_SECONDS}秒）"}
    except Exception as e:
        return {"ok": False, "error": f"搜索失败: {e}"}


def _fallback_search(pattern: str, glob_filter: str, max_results: int) -> Dict[str, Any]:
    """ripgrep 不可用时的 Python 降级搜索。"""
    import re
    try:
        regex = re.compile(pattern, re.IGNORECASE)
    except re.error as e:
        return {"ok": False, "error": f"无效正则: {e}"}

    glob_pat = glob_filter or "*.py"
    matches = []
    for fp in BASE_DIR.rglob(glob_pat):
        if any(skip in fp.parts for skip in {".git", "node_modules", "__pycache__"}):
            continue
        if not fp.is_file() or fp.stat().st_size > 1_000_000:
            continue
        try:
            for i, line in enumerate(fp.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if regex.search(line):
                    matches.append({"file": str(fp.relative_to(BASE_DIR)), "line": str(i), "text": line.strip()})
                    if len(matches) >= max_results:
                        break
        except Exception:
            continue
        if len(matches) >= max_results:
            break

    return {"ok": True, "pattern": pattern, "total_matches": len(matches), "shown": len(matches),
            "matches": matches, "note": "降级搜索（rg 不可用）"}


def glob_find(pattern: str, max_results: int = MAX_RESULTS) -> Dict[str, Any]:
    """按文件名模式查找文件。

    Args:
        pattern: glob 模式（如 "*.py"、"**/test_*.ts"、"*config*"）
        max_results: 最大返回数
    """
    if not pattern or not pattern.strip():
        return {"ok": False, "error": "模式不能为空"}

    try:
        found: List[Dict[str, Any]] = []
        for fp in BASE_DIR.rglob(pattern.strip()):
            if any(skip in fp.parts for skip in {".git", "node_modules", "__pycache__", ".cache"}):
                continue
            rel = str(fp.relative_to(BASE_DIR)).replace("\\", "/")
            entry: Dict[str, Any] = {"path": rel, "type": "dir" if fp.is_dir() else "file"}
            if fp.is_file():
                entry["size"] = fp.stat().st_size
            found.append(entry)
            if len(found) >= max_results:
                break

        return {"ok": True, "pattern": pattern, "total": len(found), "files": found}
    except Exception as e:
        return {"ok": False, "error": f"查找失败: {e}"}
