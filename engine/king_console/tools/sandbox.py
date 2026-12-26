"""
路径权限沙箱 — 控制 Tool-Calling 层可访问的文件范围。

设计原则：
- 复用 config/king_permissions.json 的权限模型
- Path.resolve() + startswith(BASE_DIR) 双重防路径穿越
- 不 import 主服务任何模块（进程隔离）
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import List

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # OneTakeMVP/

PERMISSIONS_FILE = BASE_DIR / "config" / "king_permissions.json"

# ── 加载权限配置（回退到硬编码） ──────────────────────────
_DEFAULT_FORBIDDEN = [
    ".cursor/rules/",
    ".git/",
    "node_modules/",
    "data/property/",
]


def _load_forbidden_paths() -> List[str]:
    """从 king_permissions.json 加载 forbidden_paths，失败时用硬编码。"""
    try:
        if PERMISSIONS_FILE.exists():
            cfg = json.loads(PERMISSIONS_FILE.read_text(encoding="utf-8"))
            paths = cfg.get("forbidden_paths", [])
            if paths:
                return [p.rstrip("/") + "/" if not p.endswith("/") else p for p in paths]
    except Exception:
        pass
    return list(_DEFAULT_FORBIDDEN)


FORBIDDEN_PATHS = _load_forbidden_paths()

# ── 写入白名单（只允许写这些目录树） ─────────────────────
_DEFAULT_WRITABLE = [
    "scripts/",
    "king_console/",
    "api/",
    "services/",
    "api_gateway/",
    "config/",
    "docs/",
    "siqqis_core/",
    "human_review/",
    "tests/",
    "data/",
]


def _load_writable_paths() -> List[str]:
    try:
        if PERMISSIONS_FILE.exists():
            cfg = json.loads(PERMISSIONS_FILE.read_text(encoding="utf-8"))
            paths = cfg.get("writable_paths", [])
            if paths:
                return [p.rstrip("/") + "/" for p in paths]
    except Exception:
        pass
    return list(_DEFAULT_WRITABLE)


WRITABLE_PATHS = _load_writable_paths()


# ── 权限检查 ──────────────────────────────────────────────

def check_write_allowed(rel_path: str) -> bool:
    """检查给定的相对路径是否允许写入。必须同时满足：不在 forbidden 中、在 writable 白名单中。"""
    if not check_read_allowed(rel_path):
        return False
    try:
        clean = rel_path.lstrip("/").lstrip("./")
        rel_posix = clean.replace("\\", "/")
        return any(rel_posix.startswith(wp) for wp in WRITABLE_PATHS)
    except (ValueError, OSError):
        return False


def check_read_allowed(rel_path: str) -> bool:
    """检查给定的相对路径是否允许读取。

    Args:
        rel_path: 相对于项目根目录的路径（如 "scripts/governance.py"）

    Returns:
        True 表示允许读取，False 表示禁止。
    """
    try:
        # 规范化：去掉前导 / 和 ./
        clean = rel_path.lstrip("/").lstrip("./")
        resolved = (BASE_DIR / clean).resolve()

        # 防路径穿越：必须在 BASE_DIR 内
        if not str(resolved).startswith(str(BASE_DIR)):
            return False

        # 检查 forbidden 列表
        rel = resolved.relative_to(BASE_DIR).as_posix() + "/"
        for forbidden in FORBIDDEN_PATHS:
            fb = forbidden.rstrip("/") + "/"
            if rel.startswith(fb) or rel == fb:
                return False

        return True
    except (ValueError, OSError):
        return False


def safe_resolve(rel_path: str) -> Path | None:
    """将相对路径安全解析为绝对路径。

    Returns:
        解析后的 Path，如果路径不安全则返回 None。
    """
    try:
        clean = rel_path.lstrip("/").lstrip("./")
        resolved = (BASE_DIR / clean).resolve()

        if not str(resolved).startswith(str(BASE_DIR)):
            return None

        return resolved
    except (ValueError, OSError):
        return None
