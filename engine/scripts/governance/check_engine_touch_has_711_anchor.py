#!/usr/bin/env python3
"""动引擎/流水线暂存变更 · 文件头须含太极 + ADR-0041 指针（硬门禁 · 缺指针 exit 1）."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from engine_touch_policy import is_engine_touch
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = Path(__file__).resolve().parent.parent.parent
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

NEEDLES = (
    "ADR-0041",
    "TAIJI_ASYNC_LOOP_TOPOLOGY_ENGINE_OBSERVABILITY_V1.md",
    "太极锚点",
)


def _staged_files() -> list[str]:
    r = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        cwd=str(BASE),
        capture_output=True,
        text=True,
        creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
    )
    if r.returncode != 0:
        return []
    return [p.strip().replace("\\", "/") for p in r.stdout.splitlines() if p.strip()]


def main() -> int:
    notes: list[str] = []
    for rel in _staged_files():
        if not is_engine_touch(rel):
            continue
        path = BASE / rel
        if not path.is_file():
            continue
        try:
            head = path.read_text(encoding="utf-8", errors="replace")[:16000]
        except OSError as exc:
            notes.append(f"{rel}: 无法读取 ({exc})")
            continue
        missing = [n for n in NEEDLES if n not in head]
        if missing:
            notes.append(f"{rel}: 文件头缺少指针 {missing}（须含太极锚点 + ADR-0041）")
    if notes:
        print("\n[太极/ADR-0041·硬门禁] 动引擎暂存文件缺少文件头指针（阻塞提交）：")
        for n in notes:
            print(f"  ❌ {n}")
        print("  SSOT: docs/00-overview/TAIJI_UNIQUENESS_POINTER.md\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
