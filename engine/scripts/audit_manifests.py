"""Shim: moved to scripts/governance/audit_manifests.py"""

import os, sys, warnings

warnings.warn(
    "scripts/audit_manifests.py moved to scripts/governance/audit_manifests.py", DeprecationWarning, stacklevel=2
)
_real = os.path.join(os.path.dirname(os.path.abspath(__file__)), "governance", "audit_manifests.py")
if __name__ == "__main__":
    sys.argv[0] = _real
    _g = {"__name__": "__main__", "__file__": _real, "__builtins__": __builtins__}
    with open(_real, "r", encoding="utf-8") as _f:
        exec(compile(_f.read(), _real, "exec"), _g)
else:
    import importlib

    _mod = importlib.import_module("scripts.governance.audit_manifests")
    sys.modules[__name__] = _mod
