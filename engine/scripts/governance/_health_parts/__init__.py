"""_health_parts: split from governance_health_check.py."""
import sys, importlib, types, os
from pathlib import Path

# Pre-calculate project root and inject sys.path BEFORE loading sub-modules
_PKG_DIR = os.path.dirname(__file__)  # scripts/governance/_health_parts
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_PKG_DIR)))  # project root
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

_self = sys.modules[__name__]
_self._PROJECT_ROOT = str(_PROJECT_ROOT)
_self.BASE_DIR = Path(_PROJECT_ROOT)

def _inject_self(module):
    for key in dir(_self):
        if not key.startswith("__"):
            module.__dict__[key] = getattr(_self, key)
    module._PROJECT_ROOT = _PROJECT_ROOT
    module.BASE_DIR = Path(_PROJECT_ROOT)

def _load_sub(name, mod_var):
    mod = types.ModuleType(__package__ + "." + name)
    mod_path = os.path.join(_PKG_DIR, name + ".py")
    mod.__file__ = mod_path
    _inject_self(mod)
    sys.modules[__package__ + "." + name] = mod
    with open(mod_path, "r", encoding="utf-8") as f:
        code = compile(f.read(), mod_path, 'exec')
    exec(code, mod.__dict__)
    # Re-inject BASE_DIR after exec (in case sub-module code overrode it)
    mod.BASE_DIR = Path(_PROJECT_ROOT)
    for key in dir(mod):
        if not key.startswith("__"):
            _self.__dict__[key] = getattr(mod, key)

_load_sub("_common_health", "_mod0")
_load_sub("_checks", "_mod1")
_load_sub("_health_main", "_mod2")

__all__ = [n for n in dir() if not n.startswith('__')]
