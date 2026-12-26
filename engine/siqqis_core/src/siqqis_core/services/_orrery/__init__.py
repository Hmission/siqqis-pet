"""_orrery: split from kernel_orrery_service.py."""
import sys, importlib, types, os
from pathlib import Path

# Pre-calculate project root
_PKG_DIR = os.path.dirname(__file__)
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(_PKG_DIR)))))
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

_self = sys.modules[__name__]
_self._PROJECT_ROOT = str(_PROJECT_ROOT)

# Load _common_orrery
_mod0 = types.ModuleType(__package__ + '._common_orrery')
_mod_path = os.path.join(_PKG_DIR, "_common_orrery.py")
_mod0.__file__ = _mod_path
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod0.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._common_orrery"] = _mod0
with open(_mod_path, "r", encoding="utf-8") as _f:
    _code = compile(_f.read(), _mod_path, "exec")
exec(_code, _mod0.__dict__)
for _key in dir(_mod0):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod0, _key)

# Load _stats (before _query: build_orrery_live_payload needs load_north_star_governance/711)
_mod1 = types.ModuleType(__package__ + '._stats')
_mod_path = os.path.join(_PKG_DIR, "_stats.py")
_mod1.__file__ = _mod_path
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod1.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._stats"] = _mod1
with open(_mod_path, "r", encoding="utf-8") as _f:
    _code = compile(_f.read(), _mod_path, "exec")
exec(_code, _mod1.__dict__)
for _key in dir(_mod1):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod1, _key)

# Load _query (depends on _stats symbols: load_north_star_governance, load_north_star_711)
_mod2 = types.ModuleType(__package__ + '._query')
_mod_path = os.path.join(_PKG_DIR, "_query.py")
_mod2.__file__ = _mod_path
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod2.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._query"] = _mod2
with open(_mod_path, "r", encoding="utf-8") as _f:
    _code = compile(_f.read(), _mod_path, "exec")
exec(_code, _mod2.__dict__)
for _key in dir(_mod2):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod2, _key)

# Load _index
_mod3 = types.ModuleType(__package__ + '._index')
_mod_path = os.path.join(_PKG_DIR, "_index.py")
_mod3.__file__ = _mod_path
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod3.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._index"] = _mod3
with open(_mod_path, "r", encoding="utf-8") as _f:
    _code = compile(_f.read(), _mod_path, "exec")
exec(_code, _mod3.__dict__)
for _key in dir(_mod3):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod3, _key)

# Load _genome_service
_mod4 = types.ModuleType(__package__ + '._genome_service')
_mod_path = os.path.join(_PKG_DIR, "_genome_service.py")
_mod4.__file__ = _mod_path
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod4.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._genome_service"] = _mod4
with open(_mod_path, "r", encoding="utf-8") as _f:
    _code = compile(_f.read(), _mod_path, "exec")
exec(_code, _mod4.__dict__)
for _key in dir(_mod4):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod4, _key)

__all__ = [n for n in dir() if not n.startswith('__')]
