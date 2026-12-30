#!/usr/bin/env python
"""Qoder PostToolUse hook — AST 安全裁剪自动触发 (Wave D D1-R3).

在 Read 大文件后自动运行 ast_safe_trim，缓存裁剪版本，
并通过 stderr 提示 Agent 使用裁剪后内容。

策略:
  1. 非 Read → 放行 (exit 0)
  2. 非 .py 文件 → 放行
  3. 文件 ≤300 行 → 放行
  4. .py 文件 >300 行 → ast_safe_trim → 缓存 → stderr 提示
  5. 逃生口: SIQQIS_SKIP_AST_TRIM=1

缓存: data/session_runtime/{sid}/ast_trim/{file_hash}.py
"""

import hashlib
import json
import os
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
_TRIM_CACHE_TTL = 1800  # 30 min
_LARGE_FILE_THRESHOLD = 300
_MAX_TRIM_LINES = 200


def _session_id() -> str:
    return os.environ.get("DWS_SESSION", "unknown")


def _extract_file_path(payload: dict) -> str:
    """从 hook 事件中提取 Read 的 file_path。

    2026-09-09 接线时发现真因：本函数只查 top-level 与 `arguments`，
    而 Qoder 的 PostToolUse payload 把参数嵌在 **`tool_input`** 里（同 gate-guard）
    → 永远拿不到路径，在“无 file_path”处静默 exit 0（组上有器官名、实为空转）。
    """
    for container in (payload, payload.get("tool_input"), payload.get("arguments"),
                      payload.get("toolResponse"), payload.get("tool_response")):
        if not isinstance(container, dict):
            continue
        for k in ("file_path", "filePath", "path"):
            v = container.get(k)
            if isinstance(v, str) and v:
                return v
    return ""


def _is_python_file(file_path: str) -> bool:
    return file_path.lower().endswith(".py")


def _trim_cache_dir(sid: str) -> Path:
    return BASE_DIR / "data" / "session_runtime" / sid / "ast_trim"


def _file_cache_key(file_path: str) -> str:
    """Generate deterministic cache key from absolute path."""
    return hashlib.md5(str(Path(file_path).resolve()).encode()).hexdigest()[:12]


def _run_ast_trim(file_path: str) -> dict:
    """Run ast_safe_trim via context_preprocessor. Returns result dict or error."""
    try:
        sys.path.insert(0, str(BASE_DIR))
        from scripts.session.context_preprocessor import ContextPreprocessor
        cp = ContextPreprocessor()
        result = cp.ast_safe_trim(file_path, max_lines=_MAX_TRIM_LINES)
        return result
    except Exception as e:
        return {"ok": False, "error": str(e)}


def main() -> None:
    if os.environ.get("SIQQIS_SKIP_AST_TRIM") == "1":
        sys.exit(0)

    # ── 1. 读取 stdin hook 事件 ──
    raw = ""
    payload: dict = {}
    try:
        raw = sys.stdin.read()
        if raw.strip():
            payload = json.loads(raw)
    except (json.JSONDecodeError, Exception):
        pass

    # ── 2. 非 Read → 放行 ──
    tool_name = ""
    for k in ("tool_name", "toolName", "name"):
        v = payload.get(k)
        if isinstance(v, str) and v:
            tool_name = v.lower()
            break
    if tool_name != "read":
        sys.exit(0)

    file_path = _extract_file_path(payload)
    if not file_path:
        sys.exit(0)

    # ── 3. 非 Python → 放行 ──
    if not _is_python_file(file_path):
        sys.exit(0)

    # ── 4. 检查行数 → 小文件放行 ──
    try:
        from pathlib import Path as _P
        actual_path = _P(file_path)
        if not actual_path.is_absolute():
            actual_path = BASE_DIR / file_path
        if not actual_path.exists():
            sys.exit(0)
        line_count = len(actual_path.read_text(encoding="utf-8", errors="ignore").splitlines())
        if line_count <= _LARGE_FILE_THRESHOLD:
            sys.exit(0)
    except Exception:
        sys.exit(0)

    # ── 5. 大文件 → AST 安全裁剪 ──
    sid = _session_id()
    cache_key = _file_cache_key(str(actual_path))
    cache_dir = _trim_cache_dir(sid)
    cache_file = cache_dir / f"{cache_key}.py"
    cache_meta = cache_dir / f"{cache_key}.meta.json"

    # 检查缓存
    if cache_file.exists() and cache_meta.exists():
        try:
            meta = json.loads(cache_meta.read_text(encoding="utf-8"))
            if time.time() - meta.get("cached_at", 0) < _TRIM_CACHE_TTL:
                trimmed_lines = meta.get("total_trimmed", 0)
                msg = (
                    f"\n[AST-TRIM] 缓存命中: {actual_path.name} "
                    f"({line_count}→{trimmed_lines} 行)\n"
                    f"  裁剪版: {cache_file}\n"
                    f"  建议优先阅读裁剪版以减少上下文占用\n"
                )
                sys.stderr.write(msg)
                sys.exit(0)
        except Exception:
            pass

    # 执行裁剪
    result = _run_ast_trim(str(actual_path))
    if not result.get("ok"):
        sys.exit(0)

    trimmed_content = result.get("trimmed", "")
    if not trimmed_content:
        sys.exit(0)

    # 写入缓存
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(trimmed_content, encoding="utf-8")
        cache_meta.write_text(json.dumps({
            "source": str(actual_path),
            "total_original": result.get("total_original", line_count),
            "total_trimmed": result.get("total_trimmed", len(trimmed_content.splitlines())),
            "trimmed_lines": result.get("trimmed_lines", 0),
            "cached_at": time.time(),
        }, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

    trimmed_info = result.get("total_trimmed", "?")
    msg = (
        f"\n[AST-TRIM] 大文件裁剪完成: {actual_path.name} "
        f"({line_count}→{trimmed_info} 行)\n"
        f"  裁剪版: {cache_file}\n"
        f"  保留: import/class/def 签名 + docstring\n"
        f"  建议后续使用裁剪版以节省上下文\n"
    )
    sys.stderr.write(msg)
    sys.exit(0)


if __name__ == "__main__":
    main()
