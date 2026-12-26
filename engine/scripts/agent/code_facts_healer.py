"""ADR-0230 P10+12: code_facts_healer.py -> code_facts_healer_impl/_body.py (模式A)."""
import sys, os
_PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJ not in sys.path:
    sys.path.insert(0, _PROJ)
from scripts.agent.code_facts_healer_impl import *  # noqa: F403

# ADR-0380 Wave 3 · 修「可导入但不可执行」：模式A 的 `import *` 只搬名字、不搬
# `__name__`，所以 _body 里的 `if __name__ == "__main__"` 分支在本文件被直接执行时
# 永不通电（空转返回 rc=0，比崩溃更危险 —— 见审计报告 §5 / §10A.7）。
# 刻意不用 runpy：本文件顶部已经 import 过 _body，再 run_module
# 会把该模块**执行第二遍**，而这些 body 有模块级副作用。
# 入口名按 body 实写为 `main`；`import *` 不会带出下划线名，故显式定位到 body 模块。
if __name__ == "__main__":
    from scripts.agent.code_facts_healer_impl._body import main as _siqqis_core_entry
    raise SystemExit(_siqqis_core_entry())
