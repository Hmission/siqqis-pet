"""SIQQIS_CORE api_gateway — API网关（限流/熔断/安全）"""

import os as _os

# __path__ 扩展：新代码优先（本目录），老代码回退（根目录同名包）
_legacy_dir = _os.path.normpath(_os.path.join(_os.path.dirname(__file__), "..", "..", "..", "..", "api_gateway"))
if _os.path.isdir(_legacy_dir) and _legacy_dir not in __path__:
    __path__.append(_legacy_dir)
