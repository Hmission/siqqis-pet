"""Facade: re-exports from _health_parts sub-package.
Original 3018-line file split.
"""
# 2026-09-05 P5 终验修复 v2: 旧版顶层 `from ._health_parts import *` 在以脚本路径
# 直调（python scripts/governance/governance_health_check.py --quick，kernel_judge
# SAFE_OPS 形态）时必炸 "relative import with no known parent package"。
# 改 bootstrap + 绝对导入，脚本/包/`-m` 三种形态统一兼容。
import sys as _sys
from pathlib import Path as _P

_ROOT = _P(__file__).resolve().parents[2]
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))

from scripts.governance._health_parts import *  # noqa: E402,F401,F403

# 本入口（含其 _health_parts 分片）打印 📦/✅/❌ 等字符；stdout 被重定向为管道时编码回落 GBK，
# 会在 print 处抛 UnicodeEncodeError、把全绿伪装成失败（GOV-06 家规：守门脚本自钉 UTF-8）。
# 分片文件无顶层 import、不单独成为进程，故自钉落在本入口。
for _s in (_sys.stdout, _sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

if __name__ == "__main__":
    from scripts.governance._health_parts import main as _main

    raise SystemExit(_main())
