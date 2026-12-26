"""_driver_parts: split from cursor_driver.py."""
import sys, types, os
from pathlib import Path

_PKG_DIR = os.path.dirname(__file__)
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_PKG_DIR)))
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

_self = sys.modules[__name__]
_self._PROJECT_ROOT = _PROJECT_ROOT

# Load _common_driver
_mod0 = types.ModuleType(__package__ + "._common_driver")
_mod_path = os.path.join(_PKG_DIR, "_common_driver.py")
_mod0.__file__ = _mod_path
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod0.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._common_driver"] = _mod0
with open(_mod_path, "r", encoding="utf-8") as _f:
    _code = compile(_f.read(), _mod_path, 'exec')
exec(_code, _mod0.__dict__)
for _key in dir(_mod0):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod0, _key)

# Load _step_reporter
_mod1 = types.ModuleType(__package__ + "._step_reporter")
_mod_path = os.path.join(_PKG_DIR, "_step_reporter.py")
_mod1.__file__ = _mod_path
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod1.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._step_reporter"] = _mod1
with open(_mod_path, "r", encoding="utf-8") as _f:
    _code = compile(_f.read(), _mod_path, 'exec')
exec(_code, _mod1.__dict__)
for _key in dir(_mod1):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod1, _key)

# Load _cli_adapter_cursor (ADR-0230 P2-4 二次拆分)
_mod2a = types.ModuleType(__package__ + "._cli_adapter_cursor")
_mod2a_path = os.path.join(_PKG_DIR, "_cli_adapter_cursor.py")
_mod2a.__file__ = _mod2a_path
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod2a.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._cli_adapter_cursor"] = _mod2a
with open(_mod2a_path, "r", encoding="utf-8") as _f:
    _code = compile(_f.read(), _mod2a_path, 'exec')
exec(_code, _mod2a.__dict__)
for _key in dir(_mod2a):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod2a, _key)

# Load _cli_adapter_forwarder (ADR-0230 P2-4 二次拆分)
_mod2b = types.ModuleType(__package__ + "._cli_adapter_forwarder")
_mod2b_path = os.path.join(_PKG_DIR, "_cli_adapter_forwarder.py")
_mod2b.__file__ = _mod2b_path
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod2b.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._cli_adapter_forwarder"] = _mod2b
with open(_mod2b_path, "r", encoding="utf-8") as _f:
    _code = compile(_f.read(), _mod2b_path, 'exec')
exec(_code, _mod2b.__dict__)
for _key in dir(_mod2b):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod2b, _key)

# Load _cli_adapter facade (ADR-0230 P2-4: 退化为 facade)
_mod2 = types.ModuleType(__package__ + "._cli_adapter")
_mod2_path = os.path.join(_PKG_DIR, "_cli_adapter.py")
_mod2.__file__ = _mod2_path
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod2.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._cli_adapter"] = _mod2
with open(_mod2_path, "r", encoding="utf-8") as _f:
    _code = compile(_f.read(), _mod2_path, 'exec')
exec(_code, _mod2.__dict__)
for _key in dir(_mod2):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod2, _key)

# Load _mcp_adapter
_mod3 = types.ModuleType(__package__ + "._mcp_adapter")
_mod_path = os.path.join(_PKG_DIR, "_mcp_adapter.py")
_mod3.__file__ = _mod_path
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod3.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._mcp_adapter"] = _mod3
with open(_mod_path, "r", encoding="utf-8") as _f:
    _code = compile(_f.read(), _mod_path, 'exec')
exec(_code, _mod3.__dict__)
for _key in dir(_mod3):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod3, _key)

# Load _driver_main
_mod4 = types.ModuleType(__package__ + "._driver_main")
_mod_path = os.path.join(_PKG_DIR, "_driver_main.py")
_mod4.__file__ = _mod_path
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod4.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._driver_main"] = _mod4
with open(_mod_path, "r", encoding="utf-8") as _f:
    _code = compile(_f.read(), _mod_path, 'exec')
exec(_code, _mod4.__dict__)
for _key in dir(_mod4):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod4, _key)

__all__ = [n for n in dir() if not n.startswith('__')]
