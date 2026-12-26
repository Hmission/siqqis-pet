"""
文件操作工具 — read_file / list_dir / write_file / edit_file。

所有操作通过 sandbox 权限检查后才执行。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

from .sandbox import BASE_DIR, check_read_allowed, check_write_allowed, safe_resolve

# ── 常量 ──────────────────────────────────────────────────
MAX_FILE_SIZE = 100_000  # 最大读取字节数（~100KB，防 token 爆炸）
MAX_LIST_ENTRIES = 200   # list_dir 最大条目数


def read_file(path: str) -> Dict[str, Any]:
    """读取项目文件内容。

    Args:
        path: 相对于项目根目录的文件路径

    Returns:
        {"ok": True, "path": ..., "content": ..., "lines": ...} 或
        {"ok": False, "error": ...}
    """
    if not path or not path.strip():
        return {"ok": False, "error": "路径不能为空"}

    path = path.strip()

    if not check_read_allowed(path):
        return {"ok": False, "error": f"无权读取: {path}（受 forbidden_paths 限制）"}

    resolved = safe_resolve(path)
    if resolved is None:
        return {"ok": False, "error": f"路径不安全: {path}"}

    if not resolved.exists():
        return {"ok": False, "error": f"文件不存在: {path}"}

    if not resolved.is_file():
        return {"ok": False, "error": f"不是文件（可能是目录）: {path}"}

    try:
        size = resolved.stat().st_size
        if size > MAX_FILE_SIZE:
            # 读取前 MAX_FILE_SIZE 字节 + 截断提示
            content = resolved.read_bytes()[:MAX_FILE_SIZE].decode("utf-8", errors="replace")
            content += f"\n\n... [文件过大，已截断。总大小: {size} 字节，仅显示前 {MAX_FILE_SIZE} 字节]"
        else:
            content = resolved.read_text(encoding="utf-8", errors="replace")

        line_count = content.count("\n") + (1 if content and not content.endswith("\n") else 0)
        return {
            "ok": True,
            "path": path,
            "content": content,
            "lines": line_count,
            "size_bytes": size,
        }
    except Exception as e:
        return {"ok": False, "error": f"读取失败: {e}"}


def list_dir(path: str) -> Dict[str, Any]:
    """列出目录内容。

    Args:
        path: 相对于项目根目录的目录路径，空字符串表示根目录

    Returns:
        {"ok": True, "path": ..., "entries": [...]} 或
        {"ok": False, "error": ...}
    """
    path = (path or "").strip()

    # 空路径 = 根目录
    if not path:
        target = BASE_DIR
    else:
        if not check_read_allowed(path):
            return {"ok": False, "error": f"无权访问: {path}"}
        target = safe_resolve(path)
        if target is None:
            return {"ok": False, "error": f"路径不安全: {path}"}

    if not target.exists():
        return {"ok": False, "error": f"目录不存在: {path or '/'}"}

    if not target.is_dir():
        return {"ok": False, "error": f"不是目录: {path}"}

    try:
        entries = []
        for item in sorted(target.iterdir()):
            # 跳过隐藏文件（.git, .cache 等），除非明确请求
            name = item.name
            if name.startswith(".") and not path:
                continue  # 根目录下跳过隐藏目录

            entry_type = "dir" if item.is_dir() else "file"
            entry = {"name": name, "type": entry_type}

            if item.is_file():
                try:
                    entry["size"] = item.stat().st_size
                except OSError:
                    pass

            entries.append(entry)

            if len(entries) >= MAX_LIST_ENTRIES:
                entries.append({"name": "...", "type": "truncated",
                                "note": f"条目过多，已截断（最多 {MAX_LIST_ENTRIES} 条）"})
                break

        return {
            "ok": True,
            "path": path or "/",
            "entries": entries,
            "count": len(entries),
        }
    except Exception as e:
        return {"ok": False, "error": f"列出目录失败: {e}"}


# ── 写入工具 ──────────────────────────────────────────────

MAX_WRITE_SIZE = 200_000  # 最大写入字节数（防误写巨型文件）


def write_file(path: str, content: str, create_dirs: bool = False) -> Dict[str, Any]:
    """创建或覆盖文件。"""
    if not path or not path.strip():
        return {"ok": False, "error": "路径不能为空"}

    path = path.strip()
    if not check_write_allowed(path):
        return {"ok": False, "error": f"无权写入: {path}（不在 writable_paths 白名单中）"}

    resolved = safe_resolve(path)
    if resolved is None:
        return {"ok": False, "error": f"路径不安全: {path}"}

    if len(content.encode("utf-8")) > MAX_WRITE_SIZE:
        return {"ok": False, "error": f"内容过大（>{MAX_WRITE_SIZE}字节），拒绝写入"}

    try:
        if create_dirs:
            resolved.parent.mkdir(parents=True, exist_ok=True)
        elif not resolved.parent.exists():
            return {"ok": False, "error": f"父目录不存在: {resolved.parent.relative_to(BASE_DIR)}"}

        existed = resolved.exists()
        resolved.write_text(content, encoding="utf-8")
        return {
            "ok": True,
            "path": path,
            "action": "overwritten" if existed else "created",
            "size_bytes": len(content.encode("utf-8")),
            "lines": content.count("\n") + (1 if content and not content.endswith("\n") else 0),
        }
    except Exception as e:
        return {"ok": False, "error": f"写入失败: {e}"}


def edit_file(path: str, old_string: str, new_string: str) -> Dict[str, Any]:
    """精确字符串替换（等价于 Cursor 的 StrReplace）。old_string 必须在文件中唯一匹配。"""
    if not path or not path.strip():
        return {"ok": False, "error": "路径不能为空"}

    path = path.strip()
    if not check_write_allowed(path):
        return {"ok": False, "error": f"无权写入: {path}"}

    resolved = safe_resolve(path)
    if resolved is None:
        return {"ok": False, "error": f"路径不安全: {path}"}
    if not resolved.exists():
        return {"ok": False, "error": f"文件不存在: {path}"}
    if not resolved.is_file():
        return {"ok": False, "error": f"不是文件: {path}"}

    if old_string == new_string:
        return {"ok": False, "error": "old_string 与 new_string 相同，无需替换"}

    try:
        content = resolved.read_text(encoding="utf-8", errors="replace")
        count = content.count(old_string)
        if count == 0:
            return {"ok": False, "error": "old_string 在文件中未找到", "hint": "检查空白符和缩进是否完全匹配"}
        if count > 1:
            return {"ok": False, "error": f"old_string 匹配了 {count} 处（需唯一匹配）", "hint": "提供更多上下文使匹配唯一"}

        new_content = content.replace(old_string, new_string, 1)
        resolved.write_text(new_content, encoding="utf-8")
        return {
            "ok": True,
            "path": path,
            "action": "edited",
            "replacements": 1,
            "size_bytes": len(new_content.encode("utf-8")),
        }
    except Exception as e:
        return {"ok": False, "error": f"编辑失败: {e}"}
