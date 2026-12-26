"""配置 / 隔离 / 权限模块。"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict

from . import (
    CONFIG_FILE,
    DEFAULT_CONFIG,
    KING_DIR,
    PERMISSIONS_FILE,
    _FORBIDDEN_IMPORTS,
    logger,
)

_KING_FORBIDDEN_WRITE_PATHS = [
    "api/",
    "human_review/",
    "pipeline/",
    "events/",
    "api_gateway/",
    ".cursor/rules/",
    "start_review_server.py",
    "start_production_server.py",
]


def _check_process_isolation():
    """验证大王守护进程没有 import 主服务模块。"""
    import importlib
    for mod_name in _FORBIDDEN_IMPORTS:
        if mod_name in sys.modules:
            raise RuntimeError(
                f"KING-ISO-2 隔离违规: 大王守护进程不应 import 主服务模块 '{mod_name}'"
            )


def _apply_env_overrides(out: Dict[str, Any]) -> Dict[str, Any]:
    raw = os.environ.get("SIQQIS_LIFE_PORT", "").strip()
    if raw:
        try:
            port = int(raw)
        except ValueError:
            logger.warning("SIQQIS_LIFE_PORT 非整数: %s", raw)
        else:
            if 1 <= port <= 65535:
                out["console_port"] = port
    return out


def load_king_config() -> Dict[str, Any]:
    """加载大王配置（不走主服务 ConfigManager）。"""
    if not CONFIG_FILE.exists():
        save_king_config(DEFAULT_CONFIG)
        return _apply_env_overrides(DEFAULT_CONFIG.copy())
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        out = DEFAULT_CONFIG.copy()
        out.update({k: v for k, v in data.items() if k in DEFAULT_CONFIG})
        return _apply_env_overrides(out)
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("配置读取失败: %s", e)
        return _apply_env_overrides(DEFAULT_CONFIG.copy())


def save_king_config(config: Dict[str, Any]) -> None:
    """保存大王配置。"""
    KING_DIR.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def load_permissions() -> Dict[str, Any]:
    """加载权限白名单。"""
    if not PERMISSIONS_FILE.exists():
        return {"writable_paths": ["data/king_evolution/"], "readable_paths": ["**"]}
    try:
        with open(PERMISSIONS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {"writable_paths": ["data/king_evolution/"], "readable_paths": ["**"]}


def check_patch_isolation(target_path: str) -> bool:
    """KING-ISO-4: 大王进程不可 patch 主服务代码。
    返回 True 表示允许，False 表示拒绝。
    """
    normalized = target_path.replace("\\", "/")
    for forbidden in _KING_FORBIDDEN_WRITE_PATHS:
        if normalized.startswith(forbidden):
            logger.warning(
                "KING-ISO-4: Patch 隔离拒绝 - 大王进程不可写主服务路径: %s",
                target_path,
            )
            return False
    return True


def check_write_allowed(target_path: str) -> bool:
    """检查大王进程是否可写入目标路径。"""
    # KING-ISO-4: 先检查 Patch 双向隔离
    if not check_patch_isolation(target_path):
        return False

    perms = load_permissions()
    writable = perms.get("writable_paths", [])
    normalized = target_path.replace("\\", "/")

    # 检查 forbidden_paths
    forbidden = perms.get("forbidden_paths", [])
    for fp in forbidden:
        fp_norm = fp.replace("\\", "/")
        if normalized.startswith(fp_norm):
            logger.warning("权限拒绝(forbidden_paths): 不可写入 %s", target_path)
            return False

    for p in writable:
        if p == "**":
            return True
        if normalized.startswith(p.replace("\\", "/")):
            return True
    logger.warning("权限拒绝: 不可写入 %s", target_path)
    return False
