"""
SIQQIS_CORE — 硅炁智能体操作系统内核

提供：
- agents: 智能体注册与路由
- scripts: 执行脚本（agent_router, cognitive_map 等）
- services: 核心服务层
- utils: 工具函数
- config: 分层配置
- gateway: API 网关策略
- database: 数据持久层

D29 C3-reverse (2026-05-17): 当 sys.path.insert(0, 'siqqis_core/src') 导致本文件被优先加载时，
补充 __path__ 以包含顶层 siqqis_core/ 目录，使 siqqis_core.data_service 等顶层模块可被找到。
这是 siqqis_core/__init__.py C3 fix 的镜像——两个 __init__.py 互补以确保完整路径覆盖。
"""

from __future__ import annotations

import os as _os
import typing as _t

__version__ = "0.1.0"

_T = _t.TypeVar("_T", bound=_t.Callable[..., _t.Any] | type)

# C3-reverse: 本文件位于 siqqis_core/src/siqqis_core/__init__.py
# 当 sys.path.insert(0, 'siqqis_core/src') 让 Python 找到本包时，
# 需要把根目录 siqqis_core/ 也加入 __path__，否则 siqqis_core.data_service 等顶层子模块不可访问。
_THIS_SRC_DIR = _os.path.dirname(_os.path.abspath(__file__))  # .../siqqis_core/src/siqqis_core
_ROOT_SIQQIS_CORE = _os.path.normpath(_os.path.join(_THIS_SRC_DIR, "..", ".."))  # .../siqqis_core (2 levels up)
if _ROOT_SIQQIS_CORE not in __path__:
    __path__.append(_ROOT_SIQQIS_CORE)


def binds(**_kwargs: _t.Any) -> _t.Callable[[_T], _T]:
    """L1 绑定装饰器（ADR-0007.2）。运行时零开销，原样返回被装饰对象。"""
    def _identity(obj: _T) -> _T:
        return obj
    return _identity
