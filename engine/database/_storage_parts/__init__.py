"""_storage_parts: split from storage_bridge.py."""
import sys, importlib, types, os

_self = sys.modules[__name__]
_PKG_DIR = os.path.dirname(__file__)

# Load common (imports + small bridges)
_common = importlib.import_module("._common_bridge", package=__package__)
for _key in dir(_common):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_common, _key)

# Load course platform bridge
_mod1 = types.ModuleType(__package__ + "._course_platform_bridge")
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod1.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._course_platform_bridge"] = _mod1
_path1 = os.path.join(_PKG_DIR, "_course_platform_bridge.py")
_mod1.__dict__["__file__"] = _path1
with open(_path1, "r", encoding="utf-8") as _f:
    _code1 = compile(_f.read(), _path1, 'exec')
exec(_code1, _mod1.__dict__)
for _key in dir(_mod1):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod1, _key)

# Load storage main (PitfallBridge, AuditBridge, ChangelogBridge, StorageBridge, storage=)
_mod2 = types.ModuleType(__package__ + "._storage_main")
for _key in dir(_self):
    if not _key.startswith("__"):
        _mod2.__dict__[_key] = getattr(_self, _key)
sys.modules[__package__ + "._storage_main"] = _mod2
_path2 = os.path.join(_PKG_DIR, "_storage_main.py")
_mod2.__dict__["__file__"] = _path2
with open(_path2, "r", encoding="utf-8") as _f:
    _code2 = compile(_f.read(), _path2, 'exec')
exec(_code2, _mod2.__dict__)
for _key in dir(_mod2):
    if not _key.startswith("__"):
        _self.__dict__[_key] = getattr(_mod2, _key)

__all__ = [n for n in dir() if not n.startswith('__')]
