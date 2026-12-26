"""
Reward Signal — 显式建模 governance_score / spot_check / 711 delta 为统一的 reward 信号。

每次治理检查完成后调用 `record_reward_signal()` 追加一条 JSONL 记录到
`data/governance/reward_signal.jsonl`。

用途：
- 让 auto_scan 提案优先级由历史 reward 趋势驱动
- 为未来 GRPO/self-reward 循环提供数据基底
- 规则 apply 前后对比的 delta 追踪
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REWARD_SIGNAL_FILE = PROJECT_ROOT / "data" / "governance" / "reward_signal.jsonl"

REWARD_SIGNAL_SCHEMA_VERSION = 1
REWARD_SIGNAL_KIND = "reward_signal"

__siqqis_core_manifest__ = {
    "dimension": "memory_bus",
    "capabilities": [
        {
            "id": "reward_signal_jsonl",
            "type": "module",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "utils/reward_signal.py"},
            "upstream": ["scripts/governance/governance_health_check.py", "scripts/governance/spot_check_auto.py"],
            "downstream": ["data/governance/reward_signal.jsonl"],
        }
    ],
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def record_reward_signal(
    *,
    governance_score: int,
    governance_score_prev: Optional[int] = None,
    spot_check_verdict: Optional[str] = None,
    spot_check_pass_rate: Optional[float] = None,
    maturity_711_avg_pct: Optional[float] = None,
    maturity_711_prev_avg_pct: Optional[float] = None,
    source: str = "governance_health_check",
    trigger: str = "periodic",
    proposal_id: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Append one reward signal record."""
    gov_delta = None
    if governance_score_prev is not None:
        gov_delta = governance_score - governance_score_prev
    maturity_delta = None
    if maturity_711_avg_pct is not None and maturity_711_prev_avg_pct is not None:
        maturity_delta = round(maturity_711_avg_pct - maturity_711_prev_avg_pct, 2)

    record: Dict[str, Any] = {
        "ts": _now_iso(),
        "kind": REWARD_SIGNAL_KIND,
        "schema_version": REWARD_SIGNAL_SCHEMA_VERSION,
        "source": source,
        "trigger": trigger,
        "governance_score": governance_score,
        "governance_score_delta": gov_delta,
        "spot_check_verdict": spot_check_verdict,
        "spot_check_pass_rate": spot_check_pass_rate,
        "maturity_711_avg_pct": maturity_711_avg_pct,
        "maturity_711_delta": maturity_delta,
    }
    if proposal_id:
        record["proposal_id"] = proposal_id
    if extra:
        record.update(extra)

    _ensure_parent(REWARD_SIGNAL_FILE)
    with open(REWARD_SIGNAL_FILE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    return record


def read_reward_signal_tail(max_lines: int = 200) -> List[Dict[str, Any]]:
    """Read the most recent reward signal records."""
    if not REWARD_SIGNAL_FILE.exists():
        return []
    try:
        with open(REWARD_SIGNAL_FILE, "rb") as fh:
            fh.seek(0, 2)
            file_size = fh.tell()
            buf_size = min(file_size, max_lines * 600)
            fh.seek(max(0, file_size - buf_size))
            raw = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    items: List[Dict[str, Any]] = []
    for line in raw.strip().splitlines()[-max_lines:]:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("kind") == REWARD_SIGNAL_KIND:
            items.append(obj)
    return items


def latest_governance_score_from_signal() -> Optional[int]:
    """Quick helper: read the most recent governance_score from signal log."""
    tail = read_reward_signal_tail(max_lines=5)
    for rec in reversed(tail):
        score = rec.get("governance_score")
        if score is not None:
            return int(score)
    return None
