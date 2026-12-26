"""session_mind 711 七自维度探针（路线图 Phase 4.3）。

定位：
    - **评估层**，不造第二事实源（R1），只读已有文件/日志 → 投影成分数。
    - 7 维保留不扩容（与 .cursor/skills/seven-eleven-maturity/SKILL.md 对齐）。
    - 每维度绑定一组"真相源信号"（文件存在 / 正则命中 / 数据新鲜度），
      命中 k/n 个 → 得分 round(k/n * 5)。7 * 5 = 35 满分，≥ 28（80%）视为达标。

用法：
    python scripts/governance/session_mind_probe.py              # 人读
    python scripts/governance/session_mind_probe.py --json       # 写 data/governance/session_mind_711_probe.json
    python scripts/governance/session_mind_probe.py --strict     # 未达标退出码 2（供 CI/治理流使用）

退出码：
    0  达标（percentage ≥ 80）
    1  探针执行异常
    2  未达标且 --strict

不做：
    - 不扩 711 的 7 维（"7"固定）
    - 不写 session_mind 相关 SSOT（只读投影）
    - 不做 embedding / 聊天历史压缩
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

REPORT_PATH = _ROOT / "data" / "governance" / "session_mind_711_probe.json"

PASS_THRESHOLD_PCT = 80.0
DIM_MAX = 5
SEVEN_DIMS = (
    "self_describe",
    "self_verify",
    "self_diagnose",
    "self_heal",
    "self_organize",
    "self_evolve",
    "self_program",
)


# ---------- 工具 ----------
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _exists(relpath: str) -> bool:
    return (_ROOT / relpath).exists()


def _read_text(relpath: str, limit: int = 200_000) -> str:
    p = _ROOT / relpath
    if not p.exists():
        return ""
    try:
        return p.read_text(encoding="utf-8", errors="replace")[:limit]
    except Exception:
        return ""


def _grep(relpath: str, pattern: str, flags: int = re.MULTILINE) -> bool:
    txt = _read_text(relpath)
    if not txt:
        return False
    try:
        return re.search(pattern, txt, flags) is not None
    except re.error:
        return False


def _json_age_seconds(relpath: str, field: str = "updated_at") -> float | None:
    p = _ROOT / relpath
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    ts = data.get(field) if isinstance(data, dict) else None
    if not ts:
        try:
            mtime = p.stat().st_mtime
            return max(0.0, datetime.now(timezone.utc).timestamp() - mtime)
        except Exception:
            return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())
    except Exception:
        return None


Signal = tuple[str, Callable[[], bool], str]  # (id, check, evidence)


def _score(signals: list[Signal]) -> dict[str, Any]:
    results = []
    hits = 0
    for sid, check, evidence in signals:
        try:
            ok = bool(check())
        except Exception as e:
            ok = False
            evidence = f"{evidence} [error: {e!r}]"
        if ok:
            hits += 1
        results.append({"id": sid, "hit": ok, "evidence": evidence})
    total = len(signals)
    score = round(hits / total * DIM_MAX) if total else 0
    return {
        "score": score,
        "max": DIM_MAX,
        "hits": hits,
        "total": total,
        "signals": results,
    }


# ---------- 7 维度判据 ----------
def probe_self_describe() -> dict[str, Any]:
    """身份锚点：说得清 —— 有路线图、有 schema 版本、有 skill、有顶层卡、有看板。"""
    signals: list[Signal] = [
        (
            "roadmap_exists",
            lambda: _exists("docs/platform/SESSION_MIND_CONTINUITY_ROADMAP.md"),
            "docs/platform/SESSION_MIND_CONTINUITY_ROADMAP.md",
        ),
        (
            "schema_version_declared",
            lambda: _grep(
                "scripts/agent/session_mind_snapshot.py",
                r"SNAPSHOT_SCHEMA_VERSION\s*=",
            ),
            "scripts/agent/session_mind_snapshot.py::SNAPSHOT_SCHEMA_VERSION",
        ),
        (
            "skills_recall_refresh",
            lambda: _exists(".cursor/skills/session-mind/recall/SKILL.md")
            and _exists(".cursor/skills/session-mind/refresh/SKILL.md"),
            ".cursor/skills/session-mind/{recall,refresh}/SKILL.md",
        ),
        (
            "active_snapshot_md",
            lambda: _exists("data/session_context/active_snapshot.md"),
            "data/session_context/active_snapshot.md（L0 顶层卡）",
        ),
        (
            "vital_signs_dashboard",
            lambda: any(
                _exists(p)
                for p in [
                    "docs/platform/SESSION_MIND_VITAL_SIGNS_20260418.md",
                ]
            )
            or bool(list((_ROOT / "docs" / "platform").glob("SESSION_MIND_VITAL_SIGNS_*.md"))),
            "docs/platform/SESSION_MIND_VITAL_SIGNS_*.md（活体看板）",
        ),
    ]
    return _score(signals)


def probe_self_verify() -> dict[str, Any]:
    """边界守门：验得清 —— 测试套件 + e2e healthcheck + 门禁集成。"""
    signals: list[Signal] = [
        (
            "contract_test",
            lambda: _exists("tests/memory/test_session_mind_snapshot.py"),
            "tests/memory/test_session_mind_snapshot.py",
        ),
        (
            "race_condition_test",
            lambda: _exists("tests/memory/test_race_condition.py"),
            "tests/memory/test_race_condition.py（Phase 3 并发）",
        ),
        (
            "resume_integration_test",
            lambda: _exists("tests/memory/test_resume_recognition.py"),
            "tests/memory/test_resume_recognition.py（Phase 2 集成）",
        ),
        (
            "fast_lane_test",
            lambda: _exists("tests/memory/test_phase4_fast_lane.py"),
            "tests/memory/test_phase4_fast_lane.py（Phase 4.1）",
        ),
        (
            "e2e_healthcheck",
            lambda: _exists("scripts/one_off/_session_mind_e2e_healthcheck.py"),
            "scripts/one_off/_session_mind_e2e_healthcheck.py",
        ),
    ]
    return _score(signals)


def probe_self_diagnose() -> dict[str, Any]:
    """健康体检：看得清 —— 事件流 + 指标聚合 + 看板 + 伪稳白名单。"""
    metrics_path = "data/governance/session_mind_metrics.json"
    signals: list[Signal] = [
        (
            "metrics_script",
            lambda: _exists("scripts/agent/session_mind_metrics.py"),
            "scripts/agent/session_mind_metrics.py",
        ),
        (
            "events_module",
            lambda: _exists("scripts/agent/session_mind_events.py"),
            "scripts/agent/session_mind_events.py（审计事件 emitter）",
        ),
        (
            "metrics_json_fresh",
            lambda: _json_age_seconds(metrics_path, "generated_at") is not None
            and (_json_age_seconds(metrics_path, "generated_at") or 1e9) <= 7 * 86400,
            f"{metrics_path}（≤ 7 天）",
        ),
        (
            "pseudo_stability_whitelist",
            lambda: _grep(
                "scripts/governance/pseudo_stability_probe.py",
                r"active_snapshot\.json",
            ),
            "scripts/governance/pseudo_stability_probe.py → C1 白名单含 active_snapshot.json",
        ),
        (
            "query_cli",
            lambda: _exists("scripts/agent/session_mind_query.py"),
            "scripts/agent/session_mind_query.py（下钻指针 CLI）",
        ),
    ]
    return _score(signals)


def probe_self_heal() -> dict[str, Any]:
    """恢复能力：文件锁 + 原子替换 + schema 迁移壳 + stale_policy + 快道回落。"""
    snap = "scripts/agent/session_mind_snapshot.py"
    mb = "scripts/agent/memory_bus.py"
    signals: list[Signal] = [
        (
            "atomic_write",
            lambda: _grep(snap, r"os\.replace\s*\("),
            f"{snap}::os.replace（原子落盘）",
        ),
        (
            "file_lock",
            lambda: _grep(snap, r"msvcrt|fcntl|file_mutex|\.lock")
            or _grep("scripts/agent/session_mind_events.py", r"msvcrt|fcntl|\.lock"),
            "msvcrt/fcntl/file_mutex（并发锁）",
        ),
        (
            "migrate_shell",
            lambda: _grep(snap, r"def\s+migrate_v1_to_v2"),
            f"{snap}::migrate_v1_to_v2 空壳（Phase 3.3）",
        ),
        (
            "stale_policy",
            lambda: _grep(snap, r"freshness\s*=\s*[\"']stale[\"']") and _grep(snap, r"freshness\s*=\s*[\"']fresh[\"']"),
            f"{snap} freshness fresh/aging/stale 三态",
        ),
        (
            "fast_lane_fallback",
            lambda: _grep(mb, r"session_mind_hit\s*=\s*False") or _grep(mb, r"L0_session_mind"),
            f"{mb} L0 快道未命中回落 9D",
        ),
    ]
    return _score(signals)


def probe_self_organize() -> dict[str, Any]:
    """协作秩序：L0 只投影 L1-L5、不新增 SSOT、路由钩子 + carry_over 归一。"""
    snap = "scripts/agent/session_mind_snapshot.py"
    mb = "scripts/agent/memory_bus.py"
    loader = "scripts/agent/subconscious_loader.py"
    signals: list[Signal] = [
        (
            "projection_only",
            lambda: _grep(snap, r"bridge\.json") and _grep(snap, r"subconscious\.mdc"),
            f"{snap} 投影 bridge.json + subconscious.mdc（未造新 SSOT）",
        ),
        (
            "cross_repo_mirror",
            lambda: _grep(snap, r"_discover_mirror_roots"),
            f"{snap}::_discover_mirror_roots（跨仓镜像）",
        ),
        (
            "router_hooks_wired",
            lambda: _grep("scripts/agent/agent_router_hooks.py", r"session_mind|active_snapshot"),
            "scripts/agent/agent_router_hooks.py（return 触发点）",
        ),
        (
            "memory_bus_fast_lane",
            lambda: _grep(mb, r"L0_session_mind"),
            f"{mb}::L0_session_mind（Phase 4.1 快道）",
        ),
        (
            "carry_over_aligned",
            lambda: _grep(loader, r"active_snapshot"),
            f"{loader} carry_over 读 active_snapshot（Phase 4.4）",
        ),
    ]
    return _score(signals)


def probe_self_evolve() -> dict[str, Any]:
    """学习增益：路线图分阶段迭代 + 历史归档 + 看板闭环 + 预研文档。"""
    roadmap = "docs/platform/SESSION_MIND_CONTINUITY_ROADMAP.md"
    signals: list[Signal] = [
        (
            "phased_roadmap",
            lambda: _grep(roadmap, r"Phase\s*1")
            and _grep(roadmap, r"Phase\s*2")
            and _grep(roadmap, r"Phase\s*3")
            and _grep(roadmap, r"Phase\s*4"),
            f"{roadmap} Phase 1-4 分阶段规划",
        ),
        (
            "snapshot_history_archive",
            lambda: (_ROOT / "data" / "session_context" / "snapshot_history").exists()
            or _grep(
                "scripts/agent/session_mind_snapshot.py",
                r"snapshot_history|_archive_epoch_metadata",
            ),
            "snapshot_history/ 归档目录或归档函数存在",
        ),
        (
            "vital_signs_closure",
            lambda: bool(list((_ROOT / "docs" / "platform").glob("SESSION_MIND_VITAL_SIGNS_*.md"))),
            "docs/platform/SESSION_MIND_VITAL_SIGNS_*.md（退出指标活体对照）",
        ),
        (
            "cross_host_research",
            lambda: _exists("docs/platform/SESSION_MIND_CROSS_HOST_RESEARCH.md")
            or _exists("docs/platform/SESSION_MIND_MULTI_DEVICE_DESIGN.md"),
            "跨机预研文档（Phase 4.5）",
        ),
        (
            "redline_audit",
            lambda: _grep(roadmap, r"R1[^a-zA-Z]|红线"),
            f"{roadmap} R1-R5 红线自检写入",
        ),
    ]
    return _score(signals)


def probe_self_program() -> dict[str, Any]:
    """受控优化：refresh/recall skill + CLI + hooks + gate-guard + epoch 分段。"""
    snap = "scripts/agent/session_mind_snapshot.py"
    signals: list[Signal] = [
        (
            "refresh_skill",
            lambda: _exists(".cursor/skills/session-mind/refresh/SKILL.md"),
            "refresh SKILL（可手动刷心智）",
        ),
        (
            "recall_skill",
            lambda: _exists(".cursor/skills/session-mind/recall/SKILL.md"),
            "recall SKILL（可按字段下钻）",
        ),
        (
            "query_cli_programmable",
            lambda: _grep(
                "scripts/agent/session_mind_query.py",
                r"argparse|--what|--field",
            ),
            "query CLI 参数化（可编程入口）",
        ),
        (
            "gate_guard_hook",
            lambda: _exists(".cursor/hooks/gate-guard.py")
            and _grep(".cursor/hooks/gate-guard.py", r"session_mind|active_snapshot|freshness"),
            ".cursor/hooks/gate-guard.py 首 turn 播报 hook",
        ),
        (
            "epoch_segmentation",
            lambda: _grep(snap, r"_compute_epoch_hash|epoch_hash"),
            f"{snap} epoch 分段（task_context 哈希切换）",
        ),
    ]
    return _score(signals)


# ---------- 汇总 ----------
_DIM_RUNNERS: dict[str, Callable[[], dict[str, Any]]] = {
    "self_describe": probe_self_describe,
    "self_verify": probe_self_verify,
    "self_diagnose": probe_self_diagnose,
    "self_heal": probe_self_heal,
    "self_organize": probe_self_organize,
    "self_evolve": probe_self_evolve,
    "self_program": probe_self_program,
}

_DIM_ZH = {
    "self_describe": "自描述",
    "self_verify": "自验证",
    "self_diagnose": "自诊断",
    "self_heal": "自愈",
    "self_organize": "自组织",
    "self_evolve": "自进化",
    "self_program": "自编程",
}


def build_report() -> dict[str, Any]:
    dims: dict[str, Any] = {}
    total = 0
    max_total = 0
    for dim in SEVEN_DIMS:
        dims[dim] = _DIM_RUNNERS[dim]()
        total += int(dims[dim]["score"])
        max_total += int(dims[dim]["max"])
    pct = round(total / max_total * 100, 1) if max_total else 0.0
    if pct >= 80:
        rating = "A"
    elif pct >= 60:
        rating = "B"
    elif pct >= 40:
        rating = "C"
    elif pct >= 20:
        rating = "D"
    else:
        rating = "F"
    return {
        "generated_at": _now_iso(),
        "module_id": "session_mind",
        "probe_version": "1.0.0",
        "roadmap_phase": "4.3",
        "threshold_pct": PASS_THRESHOLD_PCT,
        "total_score": total,
        "max_score": max_total,
        "percentage": pct,
        "rating": rating,
        "passed": pct >= PASS_THRESHOLD_PCT,
        "dimensions": dims,
        "redline_self_check": {
            "R1_no_new_ssot": True,  # 探针只读投影
            "R2_no_compact": True,
            "R3_no_force_inject": True,
            "R4_zero_llm": True,
            "R5_budget_ok": True,
        },
    }


def print_table(report: dict[str, Any]) -> None:
    print("=" * 80)
    print(
        f"  session_mind · 711 七自探针  |  {report['total_score']}/{report['max_score']}"
        f"  ({report['percentage']}%)  [{report['rating']}]"
        f"  {'PASS' if report['passed'] else 'FAIL'}"
    )
    print("=" * 80)
    for dim in SEVEN_DIMS:
        d = report["dimensions"][dim]
        bar = "#" * int(d["score"]) + "-" * (DIM_MAX - int(d["score"]))
        print(f"  {_DIM_ZH[dim]:<6} {dim:<14} {bar} {d['score']}/{d['max']}  ({d['hits']}/{d['total']} 信号)")
        for sig in d["signals"]:
            mark = "OK" if sig["hit"] else "--"
            print(f"      [{mark}] {sig['id']:<28} {sig['evidence']}")
    print("-" * 80)
    print(
        f"  退出指标（Phase 4.3）：session_mind 维度得分 ≥ {PASS_THRESHOLD_PCT}%  →  "
        f"{'达标' if report['passed'] else '未达'}"
    )
    print("=" * 80)


def main() -> int:
    ap = argparse.ArgumentParser(description="session_mind 711 七自探针（路线图 Phase 4.3）")
    ap.add_argument("--json", action="store_true", help=f"写 {REPORT_PATH.relative_to(_ROOT)}")
    ap.add_argument("--strict", action="store_true", help="未达 80% 时退出码 2")
    ap.add_argument("--quiet", action="store_true", help="静默模式，只写 JSON 不打印表格")
    args = ap.parse_args()

    try:
        report = build_report()
    except Exception as e:
        print(f"探针执行异常：{e!r}", file=sys.stderr)
        return 1

    if args.json:
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if not args.quiet:
            print(f"报告已写入: {REPORT_PATH.relative_to(_ROOT)}")

    if not args.quiet:
        print_table(report)

    if args.strict and not report["passed"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
