# D-FORMAT:v1
"""Shim → siqqis_core/collector_pipeline.py (D29 C3-shim 2026-05-17)"""
import importlib.util as _util, os as _os
_REAL = _os.path.normpath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..", "collector_pipeline.py"))
_spec = _util.spec_from_file_location("_siqqis_core_collector_pipeline_impl", _REAL)
_impl = _util.module_from_spec(_spec)
_spec.loader.exec_module(_impl)
for _k, _v in vars(_impl).items():
    if not _k.startswith("__"):
        globals()[_k] = _v
del _util, _os, _REAL, _spec, _impl, _k, _v
