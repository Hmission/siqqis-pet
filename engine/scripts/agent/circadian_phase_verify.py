#!/usr/bin/env python3
"""circadian_phase_verify.py — 昼夜节律三相位集成验证

GAP-1 (iter-014): 昼夜节律 overnight 验证
仿生参考：SCN PER/CRY 转录-翻译负反馈环 → 24h free-running period

验证链路：
  1. circadian_phase.py 三相位计算正确性（确定性测试）
  2. subconscious_loader.py 注入链路完整性（检查 subconscious.mdc 含 circadian_phase 字段）
  3. 三相位覆盖度（quiet_observe/depth_cognition/governance_maintenance 全覆盖）
  4. boundary edge cases（午夜/边界切换）
  5. progression 单调性（整日逐时 progression 递增不跳变）

使用：
    python scripts/agent/circadian_phase_verify.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agent.circadian_phase import get_circadian_phase, _hour_of_day_utc, HOUR_BOUNDARIES, CYCLE_HOURS

SUBCONSCIOUS_PATH = ROOT / ".cursor" / "rules" / "subconscious.mdc"


def verify_deterministic_phases() -> dict:
    """确定性测试：三相位各自固定 UTC 小时值应返回正确 phase。"""
    test_cases = [
        (2.0, "quiet_observe", "静息观察"),
        (10.0, "depth_cognition", "深度认知"),
        (20.0, "governance_maintenance", "治理维护"),
    ]
    results = []
    all_ok = True
    for hour, expected_phase, expected_label in test_cases:
        p = get_circadian_phase(now_utc_hour=hour)
        ok = p["phase"] == expected_phase and p["phase_label"] == expected_label
        results.append(
            {
                "input_hour_utc": hour,
                "expected": expected_phase,
                "actual": p["phase"],
                "label_match": p["phase_label"] == expected_label,
                "ok": ok,
            }
        )
        if not ok:
            all_ok = False
    return {"all_ok": all_ok, "details": results}


def verify_boundary_edges() -> dict:
    """边界测试：phase 切换边界 ±1 秒应正确切换。"""
    test_cases = [
        (0.0, "quiet_observe", "午夜0点"),
        (7.999, "quiet_observe", "07:59:56→静息"),
        (8.0, "depth_cognition", "08:00→认知"),
        (8.001, "depth_cognition", "08:00:03→认知"),
        (15.999, "depth_cognition", "15:59:56→认知"),
        (16.0, "governance_maintenance", "16:00→治理"),
        (16.001, "governance_maintenance", "16:00:03→治理"),
        (23.999, "governance_maintenance", "23:59:56→治理"),
    ]
    results = []
    all_ok = True
    for hour, expected_phase, desc in test_cases:
        p = get_circadian_phase(now_utc_hour=hour)
        ok = p["phase"] == expected_phase
        results.append(
            {
                "desc": desc,
                "hour": hour,
                "expected": expected_phase,
                "actual": p["phase"],
                "ok": ok,
            }
        )
        if not ok:
            all_ok = False
    return {"all_ok": all_ok, "details": results}


def verify_progression_monotonic() -> dict:
    """progression 单调测试：0→24h 逐时采样，progression 应在每段内递增。"""
    step = 0.5  # 每30分钟采样
    prev_prog = -1
    prev_phase = None
    monotonic_breaks = []
    full_log = []

    h = 0.0
    while h < 24.0:
        p = get_circadian_phase(now_utc_hour=h)
        current_prog = p["progression"]
        current_phase = p["phase"]

        if current_phase != prev_phase:
            prev_prog = -1  # 换段重置
            prev_phase = current_phase

        if current_prog < prev_prog - 0.001:  # 容忍浮点误差
            monotonic_breaks.append(
                {
                    "hour": round(h, 4),
                    "phase": current_phase,
                    "prev_progression": round(prev_prog, 4),
                    "curr_progression": round(current_prog, 4),
                }
            )

        full_log.append(
            {
                "hour": round(h, 4),
                "shanghai": round((h + 8) % 24, 4),
                "phase": current_phase,
                "progression": round(current_prog, 4),
            }
        )

        prev_prog = current_prog
        h += step

    return {
        "all_ok": len(monotonic_breaks) == 0,
        "samples": len(full_log),
        "monotonic_breaks": monotonic_breaks,
        "phase_summary": _phase_summary(full_log),
    }


def verify_subconscious_injection() -> dict:
    """三件套接线验证：检查 subconscious.mdc 是否含 circadian_phase 字段。"""
    issues = []
    ok = True

    if not SUBCONSCIOUS_PATH.exists():
        return {"all_ok": False, "error": f"subconscious.mdc not found at {SUBCONSCIOUS_PATH}"}

    content = SUBCONSCIOUS_PATH.read_text(encoding="utf-8")

    # 必须是当前有效内容（非空非header-only）
    if len(content.strip()) < 100:
        issues.append("subconscious.mdc 内容过短")
        ok = False

    # 检查是否含circadian_phase节
    if "circadian_phase:" not in content:
        issues.append("subconscious.mdc 缺少 circadian_phase 字段")
        ok = False
    else:
        # 提取具体值
        match = re.search(r"circadian_phase:\s*(\w+)\s*\|\s*label=(\S+)", content)
        if match:
            phase_val = match.group(1)
            phase_label = match.group(2)
            valid_phases = {"quiet_observe", "depth_cognition", "governance_maintenance"}
            if phase_val not in valid_phases:
                issues.append(f"circadian_phase 值非三态之一: {phase_val}")
                ok = False
        else:
            issues.append("circadian_phase 格式异常")
            ok = False

    # 检查 progression 是否在 0-1
    match_prog = re.search(r"progression=([\d.]+)", content)
    if match_prog:
        prog_val = float(match_prog.group(1))
        if prog_val < 0 or prog_val > 1:
            issues.append(f"progression out of range: {prog_val}")
            ok = False

    return {"all_ok": ok, "issues": issues, "file_path": str(SUBCONSCIOUS_PATH)}


def _phase_summary(full_log: list) -> dict:
    """统计三相位覆盖度。"""
    counts = {}
    for entry in full_log:
        p = entry["phase"]
        counts[p] = counts.get(p, 0) + 1
    return {
        "coverage": {p: round(c / len(full_log), 3) for p, c in counts.items()},
        "all_three_present": len(counts) == 3,
    }


def verify_live_phase() -> dict:
    """live 验证：当前实际相位。"""
    p = get_circadian_phase()
    return {
        "current_phase": p["phase"],
        "phase_label": p["phase_label"],
        "hour_utc": p["hour_utc"],
        "hour_shanghai": p["hour_local_shanghai"],
        "progression": p["progression"],
        "timestamp": p["ts"],
    }


def main():
    report = {
        "gap": "GAP-1: 昼夜节律 overnight 验证 (iter-014)",
        "biomap_ref": "biomap §4 昼夜节律/生物钟",
        "verification_timestamp": get_circadian_phase()["ts"],
    }

    checks = [
        ("deterministic_phases", verify_deterministic_phases),
        ("boundary_edges", verify_boundary_edges),
        ("progression_monotonic", verify_progression_monotonic),
        ("subconscious_injection", verify_subconscious_injection),
        ("live_phase", verify_live_phase),
    ]

    all_checks_ok = True
    for name, fn in checks:
        try:
            result = fn()
            report[name] = result
            if not result.get("all_ok", True):
                all_checks_ok = False
        except Exception as e:
            report[name] = {"all_ok": False, "error": str(e)}
            all_checks_ok = False

    report["overall_all_ok"] = all_checks_ok
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(0 if all_checks_ok else 1)


if __name__ == "__main__":
    main()
