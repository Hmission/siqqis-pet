"""Engine-touching 路径判定（太极扁平执行 / 人审 / review 子系统）。

SSOT: docs/engine/SOP_DESIGN_FIRST.md
修改前置条件:
  - 与 scripts/governance/check_engine_touch_has_711_anchor.py 口径一致；改一边必须同步另一边（本模块为唯一真源）
修改约束:
  - 仅 .py；不含 tests/ 专用豁免——测试文件路径通常不以 services/workflow_flatten 开头
"""

from __future__ import annotations


def is_engine_touch(rel: str) -> bool:
    """判定暂存路径是否属于「动引擎」治理面（与 711 锚点门禁同口径）。"""
    if not rel.endswith(".py"):
        return False
    r = rel.replace("\\", "/")
    return (
        r.startswith("services/workflow_flatten")
        or r.startswith("services/workflow_review_session_bridge")
        or r.startswith("services/review_")
        or r.startswith("services/execution_queue_bridge")
        or r.startswith("api/human_qc")
        or r.startswith("api/workflow_execution_endpoints")
    )


SKETCH_TRIAD_SUFFIXES: tuple[str, ...] = (
    "00_component_sketch.md",
    "10_invariants.md",
    "20_contracts.md",
)

SUBSYSTEM_DOCS_PREFIX = "docs/engine/subsystems/"


def staged_has_sketch_triad_touch(staged_files: list[str]) -> bool:
    """是否在同一提交中改动了任一子系统的三件套之一。"""
    for rel in staged_files:
        n = rel.replace("\\", "/")
        if not n.startswith(SUBSYSTEM_DOCS_PREFIX) or "_template" in n:
            continue
        for suf in SKETCH_TRIAD_SUFFIXES:
            if n.endswith("/" + suf) or n.endswith(suf):
                return True
    return False


def staged_has_explicit_design_artifact(staged_files: list[str]) -> bool:
    """设计面：三件套 / design-delta / 顶层 SOP / ADR（用于提交说明门禁的等价物）。"""
    if staged_has_sketch_triad_touch(staged_files):
        return True
    for rel in staged_files:
        n = rel.replace("\\", "/")
        if "/30_design_deltas/" in n and n.endswith(".md"):
            return True
        if n == "docs/engine/SOP_DESIGN_FIRST.md":
            return True
        if n.startswith("docs/adr/ADR-") and n.endswith(".md"):
            return True
    return False
