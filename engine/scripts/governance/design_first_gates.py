"""太极引擎 · 设计先行 SOP — pre-commit 与 CLI 共用判定逻辑。

SSOT: docs/engine/SOP_DESIGN_FIRST.md
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from scripts.governance.engine_touch_policy import (
    is_engine_touch,
    staged_has_explicit_design_artifact,
    staged_has_sketch_triad_touch,
)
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

BASE_DIR = Path(__file__).resolve().parent.parent.parent
_GOVERNANCE_POLICY = BASE_DIR / "config" / "governance_policy.json"

COMMIT_REF_RE = re.compile(r"(?i)(design[-_\s]?delta|ADR-\d{4}|SOP_DESIGN_FIRST)")


def resolve_design_first_mode() -> str:
    """返回 off | warn | hard。

    优先级：环境变量 SIQQIS_DESIGN_FIRST_SOP_MODE > governance_policy.json#design_first_sop.mode > hard
    """
    env = (os.environ.get("SIQQIS_DESIGN_FIRST_SOP_MODE") or "").strip().lower()
    if env in ("off", "warn", "hard"):
        return env
    try:
        if _GOVERNANCE_POLICY.exists():
            data = json.loads(_GOVERNANCE_POLICY.read_text(encoding="utf-8"))
            m = (data.get("design_first_sop") or {}).get("mode", "hard")
            s = str(m).strip().lower()
            if s in ("off", "warn", "hard"):
                return s
    except Exception:
        pass
    return "hard"


def read_commit_message_from_git() -> str:
    """读 .git/COMMIT_EDITMSG（与 pre_commit_check._read_commit_message 对齐）。"""
    msg_path = BASE_DIR / ".git" / "COMMIT_EDITMSG"
    if not msg_path.exists():
        return ""
    try:
        text = msg_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]
    return "\n".join(lines).strip()


def staged_has_engine_touch(staged_files: list[str]) -> bool:
    return any(is_engine_touch(p) for p in staged_files)


def evaluate_sketch_gate(staged_files: list[str]) -> tuple[bool, list[str]]:
    """engine-touch 时须同提交含子系统三件套改动。"""
    if not staged_has_engine_touch(staged_files):
        return True, []
    if staged_has_sketch_triad_touch(staged_files):
        return True, []
    return False, [
        "动引擎暂存变更须同时暂存至少一份子系统三件套 "
        "（docs/engine/subsystems/<name>/{00_component_sketch.md,10_invariants.md,20_contracts.md} 之一，_template 除外）。"
        " SSOT: docs/engine/SOP_DESIGN_FIRST.md"
    ]


def evaluate_commit_ref_gate(staged_files: list[str], commit_msg: str) -> tuple[bool, list[str]]:
    """engine-touch 时：提交说明 **或** 同提交暂存的设计工件须可溯源到 design-delta / ADR / SOP。"""
    if not staged_has_engine_touch(staged_files):
        return True, []
    if staged_has_explicit_design_artifact(staged_files):
        return True, []
    if COMMIT_REF_RE.search(commit_msg or ""):
        return True, []
    return False, [
        "动引擎须满足其一："
        " (1) 提交说明含 `design-delta` / `ADR-xxxx` / `SOP_DESIGN_FIRST`；"
        " (2) 同提交已暂存 docs/adr/ADR-*.md 或子系统 30_design_deltas/*.md 或 SOP_DESIGN_FIRST.md。"
        " SSOT: docs/engine/SOP_DESIGN_FIRST.md §二"
    ]


def emit_and_return(mode: str, label: str, ok: bool, notes: list[str]) -> int:
    if ok:
        return 0
    prefix = f"[设计先行SOP·{label}]"
    if mode == "off":
        return 0
    if mode == "warn":
        print(f"\n{prefix} ⚠️（warn-only，不阻塞）")
        for n in notes:
            print(f"  {n}")
        print("  逃生：SIQQIS_DESIGN_FIRST_SOP_MODE=off 或 governance_policy design_first_sop.mode=off\n")
        return 0
    print(f"\n{prefix} ❌（hard block）")
    for n in notes:
        print(f"  {n}")
    print("  逃生：同提交补文档三件套 + 提交说明关键字；或 export SIQQIS_DESIGN_FIRST_SOP_MODE=warn（过渡期）\n")
    return 1


def main_sketch() -> int:
    mode = resolve_design_first_mode()
    import subprocess

    _nw = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    r = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        creationflags=_nw, encoding="utf-8", errors="replace",
    )
    staged = [p.strip().replace("\\", "/") for p in (r.stdout or "").splitlines() if p.strip()]
    ok, notes = evaluate_sketch_gate(staged)
    return emit_and_return(mode, "sketch_triad", ok, notes)


def main_commit_ref() -> int:
    mode = resolve_design_first_mode()
    import subprocess

    _nw = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    r = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        creationflags=_nw, encoding="utf-8", errors="replace",
    )
    staged = [p.strip().replace("\\", "/") for p in (r.stdout or "").splitlines() if p.strip()]
    msg = read_commit_message_from_git()
    ok, notes = evaluate_commit_ref_gate(staged, msg)
    return emit_and_return(mode, "commit_ref", ok, notes)


def run_both_for_precommit(staged_files: list[str], commit_msg: str) -> bool:
    """供 pre_commit_check 调用；hard 时任一失败返回 False。"""
    mode = resolve_design_first_mode()
    if mode == "off":
        return True
    ok1, n1 = evaluate_sketch_gate(staged_files)
    ok2, n2 = evaluate_commit_ref_gate(staged_files, commit_msg)
    if mode == "warn":
        emit_and_return(mode, "sketch_triad", ok1, n1)
        emit_and_return(mode, "commit_ref", ok2, n2)
        return True
    if not ok1:
        emit_and_return("hard", "sketch_triad", ok1, n1)
        return False
    if not ok2:
        emit_and_return("hard", "commit_ref", ok2, n2)
        return False
    return True
