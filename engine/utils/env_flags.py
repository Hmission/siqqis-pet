# -*- coding: utf-8 -*-
"""统一 env flag 判真语义 · 全仓唯一 helper。

历史事故链（必须物理闭合）：
  - V12-J-1b (2026-04-19)：env_bootstrap 被 PowerShell 空串污染后，`.env.development` 的
    SIQQIS_SYSTEM_ADMIN=true 写回进程，但部分消费端仍用 `== "true"` 严格比较 → 本地 admin 接口 403。
  - V13-J-?  (2026-04-20)：system_admin.py 的严格字面量 vs runtime-info 的宽容 `_truthy()`
    口径分裂 —— 诊断卡绿灯但权限红灯。大王原话："怎么又是这样？？？"

根因（两次同型）：
  散点式"判真"实现 —— `== "true"`、`.lower() == "true"`、
  `.strip().lower() in {"1","true"}`、白名单写漏 `"on"`/`"yes"` …
  任何一处漂移都能复活事故。

本模块提供全仓唯一入口：
  from utils.env_flags import truthy, env_truthy

严禁再在调用端手写 `== "true"` / `.lower() == "true"` —— 被
  .cursor/rules/env-flag-truthy-consistency.mdc 守护 + pre-commit 扫描 + 契约测试守住。
"""

from __future__ import annotations

import os
from typing import Optional

__all__ = ["truthy", "env_truthy", "TRUTHY_TOKENS", "FALSY_TOKENS"]


TRUTHY_TOKENS = frozenset({"1", "true", "yes", "on"})
"""承认为真的规范化 token（已 strip + lower）。"""

FALSY_TOKENS = frozenset({"0", "false", "no", "off", ""})
"""承认为假的规范化 token（已 strip + lower）· 空串显式判 False。"""


def truthy(value: Optional[str], default: bool = False) -> bool:
    """判定一个字符串值是否为布尔真 · 全仓唯一口径。

    规范化规则：
      1. None → default
      2. 去前后空白（strip）+ 小写（lower）
      3. in TRUTHY_TOKENS → True
      4. in FALSY_TOKENS  → False
      5. 其他无法识别 → default（保守策略 · 不抛异常）

    Args:
        value:   原始字符串（通常来自 os.environ.get(...) 或 .get(key, "")）。
        default: 既无法判真也无法判假时的兜底。默认 False。

    Returns:
        bool。

    Examples:
        >>> truthy("true")
        True
        >>> truthy("  TRUE \\n")
        True
        >>> truthy("1")
        True
        >>> truthy("yes")
        True
        >>> truthy("on")
        True
        >>> truthy("false")
        False
        >>> truthy("0")
        False
        >>> truthy("")        # 空串显式判 False
        False
        >>> truthy(None)      # None → default
        False
        >>> truthy(None, default=True)
        True
        >>> truthy("banana", default=True)   # 无法识别走 default
        True
    """
    if value is None:
        return default
    try:
        normalized = value.strip().lower()
    except AttributeError:
        return default
    if normalized in TRUTHY_TOKENS:
        return True
    if normalized in FALSY_TOKENS:
        return False
    return default


def env_truthy(name: str, default: bool = False) -> bool:
    """读取 env 变量并判真 · truthy() 的便捷包装。

    Args:
        name:    环境变量名，如 "SIQQIS_SYSTEM_ADMIN"。
        default: 变量未设或无法识别时的兜底。

    Returns:
        bool。

    Examples:
        >>> os.environ["FOO_ENABLED"] = "True"
        >>> env_truthy("FOO_ENABLED")
        True
        >>> env_truthy("NEVER_SET")
        False
        >>> env_truthy("NEVER_SET", default=True)
        True
    """
    return truthy(os.environ.get(name), default=default)
