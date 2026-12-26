#!/usr/bin/env python3
"""Layer-1 运行时自描述发射点与注册表对账（初期 warn-only）。

SSOT: docs/engine/INTERCEPT_POINT_REGISTRY.yaml · docs/engine/RUNTIME_SELF_DESCRIPTION_SOP.md
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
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

_REPO = Path(__file__).resolve().parent.parent.parent
_OUT = _REPO / "data" / "_governance" / "intercept_coverage.json"
_POLICY = _REPO / "config" / "governance_policy.json"

# 字符串须出现在对应路径（粗粒度对账，防漂移）
LAYER1_MARKERS: list[tuple[str, str, str]] = [
    (
        "awakeable.locator_required",
        "services/review_awakeable_registry.py",
        "awakeable.locator_required",
    ),
    (
        "awakeable.registry_miss",
        "services/review_resume_coordinator.py",
        "awakeable.registry_miss",
    ),
    (
        "engine.pause.blocking_review.attach",
        "services/workflow_flatten_execution_impl/_exec_body_parts/_common_exec.py",
        "attach_pointer_to_blocking_output",
    ),
    (
        "engine.pause.blocking_review.payload",
        "services/blocking_review_payload.py",
        "extract_blocking_review_payload",
    ),
    (
        "awakeable.review_task_id_required",
        "services/review_resume_coordinator.py",
        "awakeable.review_task_id_required",
    ),
    (
        "awakeable.lookup_miss",
        "services/review_awakeable_registry.py",
        "awakeable.lookup_miss",
    ),
    (
        "awakeable.apply_not_merged",
        "services/review_checkpoint_inspector.py",
        "awakeable.apply_not_merged",
    ),
    (
        "awakeable.ghost_blocking_output",
        "scripts/governance/check_awakeable_ghost_blocking.py",
        "awakeable.ghost_blocking_output",
    ),
    (
        "node.contract.qc_result_in_none",
        "docs/engine/subsystems/final_qc/40_gap_log.md",
        "qcResultIn=None",
    ),
]

_WS = re.compile(r"\s+")


def _contract_marker(text: str, needle: str) -> bool:
    t = _WS.sub("", text)
    n = _WS.sub("", needle)
    return n in t


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def resolve_mode() -> str:
    env = (os.environ.get("SIQQIS_SELF_DESC_COVERAGE_MODE") or "").strip().lower()
    if env in ("off", "warn", "hard"):
        return env
    try:
        if _POLICY.is_file():
            data = json.loads(_POLICY.read_text(encoding="utf-8"))
            m = (data.get("runtime_self_description") or {}).get("mode", "warn")
            s = str(m).strip().lower()
            if s in ("off", "warn", "hard"):
                return s
    except Exception:
        pass
    return "warn"


def main() -> int:
    mode = resolve_mode()
    if mode == "off":
        print("[intercept_coverage] off — skip")
        return 0

    missing: list[dict[str, str]] = []
    covered: list[str] = []

    for label, relpath, needle in LAYER1_MARKERS:
        p = _REPO / relpath.replace("/", os.sep)
        if not p.is_file():
            missing.append(
                {
                    "id": label,
                    "path": relpath,
                    "reason": "file_not_found",
                }
            )
            continue
        body = _read(p)
        if not _contract_marker(body, needle):
            missing.append({"id": label, "path": relpath, "reason": "marker_mismatch"})
        else:
            covered.append(label)

    rec = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": mode,
        "covered": covered,
        "missing": missing,
        "ssot": "docs/engine/INTERCEPT_POINT_REGISTRY.yaml",
    }
    _OUT.parent.mkdir(parents=True, exist_ok=True)
    _OUT.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")

    if missing:
        msg = "[intercept_coverage] ⚠️  Layer1 自描述发射点与登记不一致（" f"{len(missing)}/{len(LAYER1_MARKERS)}）：\n"
        for m in missing:
            msg += f"  - {m['id']}: {m.get('path')} · {m.get('reason')}\n"
        msg += f"  详情: {rec['ssot']}\n  全录: data/_governance/intercept_coverage.json\n"
        if mode == "hard":
            from scripts.governance.intercept_registry import format_intercept

            print(msg, file=sys.stderr)
            print(
                format_intercept(
                    "governance.intercept_coverage_incomplete",
                    detail=f"missing={len(missing)}",
                ),
                file=sys.stderr,
            )
            return 1
        print(msg)
    else:
        print(f"[intercept_coverage] ✅ Layer1 全绿（{len(covered)}/{len(LAYER1_MARKERS)}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
