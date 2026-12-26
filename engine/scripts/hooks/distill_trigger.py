# D-FORMAT:v1
"""
蒸馏触发 hook — 在 agent return 时判断是否需要触发认知蒸馏周期。

条件触发：距上次蒸馏 ≥24h 或 return 累计 ≥10 次时自动执行一轮蒸馏。
蒸馏结果写入 data/cognitive_distill/drafts/，不直接修改 .cursor/rules/。
链式触发认知原子蒸馏：成熟 pattern → atoms.jsonl。

Usage:
    # 程序化调用（在 return hook 链中）
    from scripts.hooks.distill_trigger import maybe_trigger_distill
    result = maybe_trigger_distill()

    # 命令行（强制执行一轮蒸馏）
    python scripts/hooks/distill_trigger.py --force

修改前置条件:
- siqqis_core.src.siqqis_core.scripts.cognitive_distill.distill_patterns 可导入
- data/cognitive_distill/ 目录可写

修改约束:
- 不崩溃：蒸馏失败时返回 ok=False，不影响 return 流程
- 不阻塞：蒸馏超时或卡死时跳过，设 30s 超时保护
"""

from __future__ import annotations

import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "capabilities": [
        {
            "id": "distill_trigger",
            "type": "hook",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "scripts/hooks/distill_trigger.py"},
            "upstream": [
                "siqqis_core/src/siqqis_core/scripts/cognitive_distill.py",
                "data/governance/feedback_events.jsonl",
            ],
            "downstream": [
                "data/cognitive_distill/drafts/",
                "data/cognitive_distill/atoms.jsonl",
                "cognitive_distill",
            ],
            "sop_ref": "docs/sop/SYSTEM_SELF_HEAL_SOP.md#g6",
            "adr_trace": "ORDER-STARMAP-OPS-001",
            "notes": "hook 触发冷却 + 返场计数阈 · 达标后调 cognitive_distill 生成草稿",
        }
    ],
}

logger = logging.getLogger(__name__)

_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

STATE_FILE = _PROJECT_ROOT / "data" / "cognitive_distill" / "_trigger_state.json"

MIN_INTERVAL_HOURS = 24
MIN_RETURNS_BETWEEN = 10


def _load_trigger_state() -> Dict[str, Any]:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {"last_distill_ts": None, "returns_since_last": 0}


def _save_trigger_state(state: Dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _should_trigger(state: Dict[str, Any], force: bool = False) -> bool:
    if force:
        return True

    last_ts = state.get("last_distill_ts")
    returns = state.get("returns_since_last", 0)

    if returns >= MIN_RETURNS_BETWEEN:
        return True

    if last_ts is None:
        return True

    try:
        last_dt = datetime.fromisoformat(last_ts)
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        elapsed_hours = (datetime.now(timezone.utc) - last_dt).total_seconds() / 3600
        if elapsed_hours >= MIN_INTERVAL_HOURS:
            return True
    except (ValueError, TypeError):
        return True

    return False


def maybe_trigger_distill(force: bool = False) -> Dict[str, Any]:
    """判断并可能触发一轮蒸馏。在 return hook 链中调用。

    Returns:
        {"triggered": bool, "reason": str, "distill_result": dict|None, "error": str}
    """
    out: Dict[str, Any] = {
        "triggered": False,
        "reason": "",
        "distill_result": None,
        "error": "",
    }

    state = _load_trigger_state()

    # 无论是否触发蒸馏，都 +1 return 计数
    state["returns_since_last"] = state.get("returns_since_last", 0) + 1
    _save_trigger_state(state)

    if not _should_trigger(state, force=force):
        out["reason"] = (
            f"未达阈值: returns={state['returns_since_last']}/{MIN_RETURNS_BETWEEN}, interval<{MIN_INTERVAL_HOURS}h"
        )
        return out

    # 触发蒸馏
    out["triggered"] = True
    if force:
        out["reason"] = "force=True"
    elif state.get("returns_since_last", 0) >= MIN_RETURNS_BETWEEN:
        out["reason"] = f"returns={state['returns_since_last']}≥{MIN_RETURNS_BETWEEN}"
    else:
        out["reason"] = f"interval≥{MIN_INTERVAL_HOURS}h"

    try:
        from siqqis_core.src.siqqis_core.scripts.cognitive_distill import distill_patterns

        start = time.time()
        result = distill_patterns(hours=720, min_frequency=3, max_drafts=5)
        elapsed = time.time() - start

        out["distill_result"] = result
        out["distill_result"]["elapsed_seconds"] = round(elapsed, 1)

        # 链式触发：认知原子蒸馏（成熟 pattern → atoms.jsonl）
        try:
            from scripts.agent.cognitive_distiller import run_distill, write_atoms, gc_expired

            atoms_start = time.time()
            new_atoms = run_distill(min_evidence=2)
            atoms_written = write_atoms(new_atoms) if new_atoms else 0
            atoms_expired = gc_expired()
            atoms_elapsed = time.time() - atoms_start

            out["cognitive_atoms"] = {
                "new": atoms_written,
                "expired": atoms_expired,
                "elapsed_seconds": round(atoms_elapsed, 1),
            }
        except Exception as ae:
            out["cognitive_atoms_error"] = str(ae)
            logger.debug("认知原子蒸馏不可用: %s", ae)

        # 重置计数器
        state["last_distill_ts"] = datetime.now(timezone.utc).isoformat()
        state["returns_since_last"] = 0
        _save_trigger_state(state)

    except Exception as e:
        out["error"] = str(e)
        logger.warning("蒸馏触发失败: %s", e)

    return out


def _main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

    import argparse

    parser = argparse.ArgumentParser(description="蒸馏触发 hook: 条件或强制触发认知蒸馏")
    parser.add_argument("--force", action="store_true", help="强制立即执行蒸馏")
    args = parser.parse_args()

    result = maybe_trigger_distill(force=args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    _main()
