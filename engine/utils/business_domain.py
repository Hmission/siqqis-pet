"""业务域（旧仓 api.* / pipeline.* / review.* / frontend.*）加载的**单一出口**（2026-09-15 批量清债）。

为什么需要它：`config/deployed_services.json._manifest` 原文明令
「一律读本表驱动，**禁止逐服务在代码里写 if 补丁**」；而本仓曾有 33 处
`from api.* import ...` 静态死 import（业务仓 OneTakeMVP 分层遗留，母仓按 ADR-0377
母子分域 + C9 不承载）。逐个文件各写一套 try/except 就是"逐服务补丁"，规范不许。

本模块只做一件事：**把"业务域能不能加载"这件事收口到一处**，并让它可机械替换：
    from utils.business_domain import load_business_symbol, load_business_module
    log_audit = load_business_symbol("api.audit_agents", "log_audit")

三条硬规则：
  R1 声明表为唯一判据：`legacy_api_domain.deployed` 为 true 才尝试导入；
     未部署 → 每模块只出声一次（INFO），返回 None，由调用方走显式降级路径；
  R2 声称已部署却加载失败 → `logger.error` **大声报**（不许 "degraded gracefully"）；
  R3 只允许旧仓前缀（api./pipeline./review./frontend.），其他模块名直接 ValueError ——
     防止本出口被拿去绕开正常 import 纪律。

只读环境；不写任何文件。
"""
from __future__ import annotations

import importlib
import json
import logging
import threading
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("siqqis_core.business_domain")

_ROOT = Path(__file__).resolve().parents[1]
_TABLE_PATH = _ROOT / "config" / "deployed_services.json"
DOMAIN_KEY = "legacy_api_domain"

# 旧仓分层前缀；非此前缀一律拒收（R3）
LEGACY_PREFIXES = ("api.", "pipeline.", "review.", "frontend.")
_LEGACY_BARE = {"api", "pipeline", "review", "frontend"}

_lock = threading.Lock()
_table_cache: Optional[dict] = None
_announced: set[str] = set()


def _services_table() -> dict:
    global _table_cache
    if _table_cache is None:
        try:
            _table_cache = (json.loads(_TABLE_PATH.read_text(encoding="utf-8")) or {}).get("services") or {}
        except Exception as e:  # noqa: BLE001
            logger.error("部署声明表不可读（%s），业务域一律按未部署处理: %s: %s",
                         _TABLE_PATH.name, type(e).__name__, e)
            _table_cache = {}
    return _table_cache


def business_domain_deployed() -> bool:
    """域级判据：本机是否部署业务仓域。声明表为唯一 SSOT。"""
    return (_services_table().get(DOMAIN_KEY) or {}).get("deployed") is True


def _guard_module_name(module: str) -> None:
    if module in _LEGACY_BARE or module.startswith(LEGACY_PREFIXES):
        return
    raise ValueError(
        f"load_business_* 只服务旧仓遗留域（{'/'.join(LEGACY_BARE)}），拒收: {module!r}；"
        "正常模块请直接 import（本出口不是绕过 import 纪律的后门）"
    )


def _load_module(module: str) -> Optional[Any]:
    _guard_module_name(module)
    if not business_domain_deployed():
        with _lock:
            if module not in _announced:
                _announced.add(module)
                logger.info("业务域未部署（声明表 %s.deployed=false）：跳过 %s，调用方走显式降级", DOMAIN_KEY, module)
        return None
    try:
        return importlib.import_module(module)
    except Exception as e:  # noqa: BLE001 - 声明说已部署却不成功＝真断链，必须大声
        logger.error("业务域断链：声明表称已部署但加载失败 %s: %s: %s", module, type(e).__name__, e)
        return None


def load_business_module(module: str) -> Optional[Any]:
    """按声明表加载业务域**模块**；未部署或失败返回 None（规则见模块头）。"""
    return _load_module(module)


def load_business_symbol(module: str, attr: str) -> Optional[Any]:
    """按声明表加载业务域模块的**符号**；未部署或失败返回 None（规则见模块头）。"""
    mod = _load_module(module)
    if mod is None:
        return None
    sym = getattr(mod, attr, None)
    if sym is None:
        logger.error("业务域断链：%s 里没有符号 %s（声明表称已部署）", module, attr)
    return sym


__all__ = [
    "DOMAIN_KEY",
    "LEGACY_PREFIXES",
    "business_domain_deployed",
    "load_business_module",
    "load_business_symbol",
]