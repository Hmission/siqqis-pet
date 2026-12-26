# D-FORMAT:v1
"""
Shim: siqqis_core/src/siqqis_core/data_service.py → siqqis_core/data_service.py

当 sys.path.insert(0, 'siqqis_core/src') 导致 Python 把 siqqis_core/src/siqqis_core/ 作为 siqqis_core 包时，
本 shim 直接加载真正的实现文件并导出所有公开符号。
无循环 import — 实现文件以独立内部名称加载。

D29 C3-shim (2026-05-17)
"""
import importlib.util as _util
import os as _os

_REAL_FILE = _os.path.normpath(
    _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..", "data_service.py")
)

# 加载为私有名，避免 sys.modules 冲突
_spec = _util.spec_from_file_location("_siqqis_core_data_service_impl", _REAL_FILE)
_impl = _util.module_from_spec(_spec)
_spec.loader.exec_module(_impl)

# 提升所有公开符号
siqqis_core_data = _impl.siqqis_core_data
SiqqisCoreDataService = _impl.SiqqisCoreDataService

# 安全提升可选符号
for _name in ("SiqqisCoreDataError", "logger"):
    if hasattr(_impl, _name):
        globals()[_name] = getattr(_impl, _name)

del _util, _os, _spec, _impl, _name
