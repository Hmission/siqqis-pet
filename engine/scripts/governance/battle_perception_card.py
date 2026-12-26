"""Battle perception spine: readonly card for 793/KG combat awareness.

修改前置条件:
- 先读 `docs/platform/SIQQIS_BATTLE_PERCEPTION_SPINE_DESIGN.md` 确认 schema 与只读边界。
- 先确认 `scripts/search/kg_engine.py` 与 `scripts/search/kg_preflight.py` 的契约没有变更。
修改约束:
- 禁止写主知识图谱、raw twin、711 分数或 retro 历史；本文件只能读取并聚合。
- 新增信号必须进入 `build_battle_perception_card` 的测试样本，避免感知分口径漂移。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# A2 防御性 import: scripts.search 是业务层（denylist），安装包不带。
# 主仓环境 import 成功 = 完整功能；安装包环境 import 失败 = 优雅降级。
try:
    from scripts.search.kg_engine import ENGINE_NAME, engine_status
    from scripts.search.kg_preflight import run_preflight
except ImportError:
    ENGINE_NAME = "unavailable"

    def engine_status(graph=None):
        return {"graph": {}, "source": {"tier": "none"}, "schema": "unavailable"}

    def run_preflight(graph=None):
        return {"ok": False, "blockers": ["scripts.search not available (bundle mode)"]}

MaturityPayload = dict[str, Any]
RetroRun = dict[str, Any]


def _load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _load_maturity(path: Path | None = None) -> MaturityPayload:
    return _load_json(path or PROJECT_ROOT / "data" / "governance" / "711_maturity_scores.json", {})


def _load_recent_retro_runs(data_dir: Path | None = None, *, limit: int = 5) -> list[RetroRun]:
    root = data_dir or PROJECT_ROOT / "data" / "governance" / "retro_runs"
    if not root.exists():
        return []
    runs: list[RetroRun] = []
    for path in sorted(root.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True):
        payload = _load_json(path, {})
        if isinstance(payload, dict):
            payload.setdefault("_path", str(path.relative_to(PROJECT_ROOT)).replace("\\", "/"))
            runs.append(payload)
        if len(runs) >= limit:
            break
    return runs


def _git_changed_count() -> int | None:
    try:
        proc = subprocess.run(
            ["git", "status", "--short"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return len([line for line in proc.stdout.splitlines() if line.strip()])


def _signal(signal_id: str, status: str, label: str, evidence: dict[str, Any], weight: float = 1.0) -> dict[str, Any]:
    return {
        "id": signal_id,
        "status": status,
        "label": label,
        "weight": weight,
        "evidence": evidence,
    }


def _grade(score: float) -> str:
    if score >= 4.5:
        return "A"
    if score >= 3.5:
        return "B"
    if score >= 2.5:
        return "C"
    return "D"


def _score_signals(signals: list[dict[str, Any]]) -> float:
    if not signals:
        return 0.0
    points = 0.0
    total = 0.0
    for item in signals:
        weight = float(item.get("weight") or 1.0)
        total += weight
        status = item.get("status")
        if status == "pass":
            points += weight
        elif status == "warn":
            points += weight * 0.55
    return round((points / total) * 5, 1) if total else 0.0


def _retro_battlefront(retro_runs: list[RetroRun]) -> dict[str, Any]:
    bucket_counts: dict[str, int] = {}
    pitfall_counts: dict[str, int] = {}
    for run in retro_runs:
        for item in (run.get("pareto_candidates") or [])[:3]:
            bucket = item.get("bucket")
            if bucket:
                bucket_counts[str(bucket)] = bucket_counts.get(str(bucket), 0) + 1
        for pitfall_id in run.get("pitfall_ids") or []:
            pitfall_counts[str(pitfall_id)] = pitfall_counts.get(str(pitfall_id), 0) + 1
    return {
        "runs": len(retro_runs),
        "pareto_top": sorted(bucket_counts.items(), key=lambda item: item[1], reverse=True)[:5],
        "pitfall_top": sorted(pitfall_counts.items(), key=lambda item: item[1], reverse=True)[:8],
        "latest": retro_runs[0].get("_path") if retro_runs else "",
    }


def build_battle_perception_card(
    *,
    graph: dict[str, Any] | None = None,
    maturity: MaturityPayload | None = None,
    retro_runs: list[RetroRun] | None = None,
    git_changed_count: int | None = None,
    active_alerts: int | None = None,
) -> dict[str, Any]:
    """Build a readonly combat-awareness card from existing truth sources."""

    kg = engine_status(graph)
    preflight = run_preflight(graph)
    maturity_payload = maturity if maturity is not None else _load_maturity()
    retro_payloads = retro_runs if retro_runs is not None else _load_recent_retro_runs()
    changed_count = git_changed_count if git_changed_count is not None else _git_changed_count()

    graph_counts = kg.get("graph") or {}
    node_count = int(graph_counts.get("node_count") or 0)
    edge_count = int(graph_counts.get("edge_count") or 0)
    maturity_avg = float(maturity_payload.get("average_percentage") or 0.0)
    weak_modules = [
        item.get("module_id")
        for item in maturity_payload.get("modules", [])
        if isinstance(item, dict) and float(item.get("percentage") or 0.0) < 90.0
    ]
    battlefront = _retro_battlefront(retro_payloads)

    signals = [
        _signal(
            "kg_graph",
            "pass" if node_count > 0 and edge_count > 0 else "fail",
            "793 主图可读",
            {"node_count": node_count, "edge_count": edge_count, "source": (kg.get("source") or {}).get("tier")},
        ),
        _signal(
            "kg_preflight",
            "pass" if preflight.get("ok") is True else "fail",
            "793 可信形状 preflight",
            {"ok": preflight.get("ok"), "blockers": preflight.get("blockers") or []},
        ),
        _signal(
            "maturity_711",
            "pass" if maturity_avg >= 95.0 else ("warn" if maturity_avg >= 80.0 else "fail"),
            "711 成熟度",
            {"average_percentage": maturity_avg, "weak_modules": weak_modules},
        ),
        _signal(
            "retro_readback",
            "pass" if battlefront["runs"] >= 2 else ("warn" if battlefront["runs"] == 1 else "missing"),
            "战斗复盘回读",
            {"runs": battlefront["runs"], "pareto_top": battlefront["pareto_top"]},
        ),
        _signal(
            "git_hygiene",
            "pass" if changed_count == 0 else ("warn" if changed_count is not None else "missing"),
            "工作区提交边界",
            {"changed_files": changed_count},
        ),
    ]
    if active_alerts is not None:
        signals.append(
            _signal(
                "active_alerts",
                "pass" if active_alerts == 0 else "warn",
                "活跃告警",
                {"active_alerts": active_alerts},
            )
        )

    score = _score_signals(signals)
    missing_or_bad = [item for item in signals if item["status"] in {"warn", "fail", "missing"}]
    skill_tree_delta = [
        {
            "skill": "感知",
            "direction": "up" if score >= 3.5 else "hold",
            "reason": "多源战斗态势已合成；剩余低分来自 warn/fail/missing 信号",
            "target": "先稳定到 3.4+，再接 UI 趋势",
        }
    ]
    next_actions = [f"处理 {item['id']}: {item['label']}" for item in missing_or_bad[:4]] or [
        "保持只读感知卡，下一步接入硅炁/技能树展示"
    ]

    return {
        "schema": "siqqis_core_battle_perception_card.v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "engine": {"name": ENGINE_NAME, "schema": kg.get("schema")},
        "perception": {
            "score": score,
            "grade": _grade(score),
            "summary": f"{len(signals)} 源合成，{len(missing_or_bad)} 个需关注信号",
        },
        "signals": signals,
        "battlefront": battlefront,
        "skill_tree_delta": skill_tree_delta,
        "next_actions": next_actions,
        "writes": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="SIQQIS_CORE battle perception spine readonly card")
    parser.add_argument("--json", action="store_true", help="Emit JSON")
    parser.add_argument("--out", default="", help="Optional JSON output path")
    args = parser.parse_args()

    payload = build_battle_perception_card()
    rendered = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        if not out_path.is_absolute():
            out_path = PROJECT_ROOT / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
