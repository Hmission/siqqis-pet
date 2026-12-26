"""SIQQIS_CORE — 认知管理系统包

D29 C3 (2026-05-17): 合并双包路径，根除 `ModuleNotFoundError: No module named 'siqqis_core.data_service'`
─────────────────────────────────────────────────────────────────────────────
根 `siqqis_core/`（顶层 .py: data_service/bindings/exceptions/collector_pipeline）
和 `siqqis_core/src/siqqis_core/`（src-layout: agents/api/services/scripts/...）是双包阴影 ADR-0086 提到过。
当 sys.path 把 `siqqis_core/src` 插到 _BASE 之前时（start_review_server.py L19-20），
`import siqqis_core.data_service` 先去 `siqqis_core/src/siqqis_core/` 找 → 找不到 → 报错。

通过 `__path__.append()` 把 `siqqis_core/src/siqqis_core` 合入根 `siqqis_core` 的搜索路径，
两个目录的 module 都能被 `import siqqis_core.X` 找到（两边无 module 名冲突）。
"""
from __future__ import annotations
import os as _os
import typing as _t

_T = _t.TypeVar("_T", bound=_t.Callable[..., _t.Any] | type)

_THIS_DIR = _os.path.dirname(_os.path.abspath(__file__))
_SRC_SIQQIS_CORE = _os.path.join(_THIS_DIR, "src", "siqqis_core")
if _SRC_SIQQIS_CORE not in __path__:
    __path__.append(_SRC_SIQQIS_CORE)


def binds(**_kwargs: _t.Any) -> _t.Callable[[_T], _T]:
    """L1 绑定装饰器（ADR-0007.2）。运行时零开销，原样返回被装饰对象。"""
    def _identity(obj: _T) -> _T:
        return obj
    return _identity
