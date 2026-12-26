# D-FORMAT:v1
"""守护进程：数据级自动复盘 + 可选 32B 洞察（零云端依赖）。"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

_DAEMON_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _DAEMON_DIR.parent

if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from utils.env_bootstrap import bootstrap as _bootstrap
_bootstrap(verbose=False)
from utils.storage_roots import (
    dual_write_data_json as _dual_write_data_json,
    get_data_root as _get_data_root,
)

_DATA_ROOT = _get_data_root()
_OUT_JSON = _DATA_ROOT / "governance" / "auto_retrospective.json"
_RETRO_STATE = _DATA_ROOT / "king_evolution" / "retrospective_state.json"


def _tail_jsonl(path: Path, max_lines: int = 400) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for ln in lines[-max_lines:]:
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except json.JSONDecodeError:
            continue
    return out


def _aggregate_gate_audit(entries: list[dict[str, Any]]) -> dict[str, Any]:
    ok = 0
    bad = 0
    for e in entries:
        r = str(e.get("result") or e.get("gate") or "").lower()
        if "pass" in r or e.get("result") == "idle":
            ok += 1
        elif r:
            bad += 1
    total = ok + bad
    return {"lines": len(entries), "pass_hint": ok, "other": bad, "pass_rate": (ok / total) if total else None}


def _aggregate_routing(entries: list[dict[str, Any]]) -> dict[str, Any]:
    ev = {}
    for e in entries:
        k = str(e.get("event") or "")
        ev[k] = ev.get(k, 0) + 1
    return {"lines": len(entries), "events": ev}


def _aggregate_model_usage(entries: list[dict[str, Any]]) -> dict[str, Any]:
    ok = sum(1 for e in entries if e.get("success") is True)
    fail = sum(1 for e in entries if e.get("success") is False)
    total = ok + fail
    return {"lines": len(entries), "success": ok, "fail": fail, "success_rate": (ok / total) if total else None}


def _aggregate_lineage_status() -> dict[str, Any]:
    try:
        import scripts.agent.evolution_lineage as el

        entries = el._read_all()
    except Exception:
        return {"error": "lineage_unavailable"}
    st: dict[str, int] = {}
    for e in entries:
        s = e.get("status") or "unknown"
        st[s] = st.get(s, 0) + 1
    return {"counts_by_status": st, "total": len(entries)}


def _runtime_tail_metrics() -> dict[str, Any]:
    p = _DATA_ROOT / "governance" / "runtime_metrics_history.jsonl"
    rows = _tail_jsonl(p, 40)
    if not rows:
        return {"lines": 0}
    last = rows[-1]
    return {
        "lines": len(rows),
        "last_kind": last.get("kind"),
        "last_api_errors": last.get("api_errors_total"),
        "last_api_requests": last.get("api_requests_total"),
    }


def _build_aggregate() -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    window_start = (now - timedelta(days=3)).isoformat()
    gate = _tail_jsonl(_PROJECT_ROOT / "logs" / "gate_audit.jsonl", 800)
    route = _tail_jsonl(_DATA_ROOT / "king_evolution" / "agent_routing_log.jsonl", 600)
    model = _tail_jsonl(_DATA_ROOT / "model_usage_unified.jsonl", 500)
    triage = _tail_jsonl(_DATA_ROOT / "king_evolution" / "triage_log.jsonl", 200)

    payload = {
        "generated_at": now.isoformat(),
        "window_days": 3,
        "window_start": window_start,
        "gate_audit": _aggregate_gate_audit(gate),
        "routing": _aggregate_routing(route),
        "model_usage": _aggregate_model_usage(model),
        "lineage": _aggregate_lineage_status(),
        "runtime_metrics_tail": _runtime_tail_metrics(),
        "triage_log_lines": len(triage),
    }
    return payload


def _insights_qwennext(aggregate: dict[str, Any]) -> str | None:
    try:
        from services.local_llm_client import call_vllm_general_sync
    except Exception:
        return None
    compact = json.dumps(aggregate, ensure_ascii=False)[:4500]
    prompt = (
        "Based on the following 3-day operational summary (JSON), list 1-3 trends or risks, "
        "one short sentence each, in Chinese. If data is empty, say 数据不足.\n\n"
        f"{compact}"
    )
    r = call_vllm_general_sync(
        prompt,
        system_prompt="You are a reliability engineer. Be concise.",
        max_tokens=400,
        temperature=0.2,
        usage_log_extra={"task": "auto_retrospective_insights"},
    )
    if not r.ok or not (r.content or "").strip():
        return None
    return (r.content or "").strip()[:2000]


def daemon_auto_retrospective() -> dict[str, Any]:
    """生成自动复盘 JSON、更新 retrospective_state、写入收件箱摘要。"""
    aggregate = _build_aggregate()
    insights = _insights_qwennext(aggregate)
    out: dict[str, Any] = {
        "aggregate": aggregate,
        "insights": insights,
    }
    _dual_write_data_json(
        "governance/auto_retrospective.json",
        json.dumps(out, ensure_ascii=False, indent=2),
    )

    now = datetime.now(timezone.utc).isoformat()
    retro: dict[str, Any] = {}
    if _RETRO_STATE.exists():
        try:
            retro = json.loads(_RETRO_STATE.read_text(encoding="utf-8"))
            if not isinstance(retro, dict):
                retro = {}
        except (json.JSONDecodeError, OSError):
            retro = {}
    retro["last_auto_retrospective_at"] = now
    retro["auto_retrospective"] = True
    retro["auto_retrospective_summary"] = (insights or "")[:500]
    _dual_write_data_json(
        "king_evolution/retrospective_state.json",
        json.dumps(retro, ensure_ascii=False, indent=2),
    )

    try:
        from scripts.agent.agent_inbox_utils import write_message

        body = (insights or "已生成 data/governance/auto_retrospective.json（无 QwenNext 洞察或数据不足）")[:1200]
        write_message(
            source="daemon",
            title="自动复盘已更新（auto_retrospective）",
            body=body,
            priority="low",
            action_required="none",
            dedup_key="auto_retrospective_digest",
        )
    except Exception:
        pass

    return {"ok": True, "path": str(_OUT_JSON), "has_insights": bool(insights)}


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def retro_state_path() -> Path:
    """复盘状态文件的单一路径来源（写方定位）。

    2026-09-06 评分体检（ADR-0376 L1）：历史上触发方 `daemon/health.py` 自拼
    `DATA_ROOT / "retrospective_state.json"`（此名已于 ADR-0380 W1 退役；而它的 DATA_ROOT 已是 king_evolution 根且
    指向热根），与本写方的 `get_data_root()/king_evolution/...`（本地根）不同根
    → 写方跑完触发方也看不见。所有读/触侧面一律改用本函数，禁第二份路径拼法。
    """
    return _RETRO_STATE


def _recent_run_within(seconds: float) -> bool:
    """用产物 mtime 作节流闸门：即使 state 没写成，也不该每轮重跑一次 LLM 复盘。"""
    if not _OUT_JSON.exists():
        return False
    import time as _time

    return (_time.time() - _OUT_JSON.stat().st_mtime) < seconds


def should_run_auto_retrospective(
    stale_human_seconds: float = 3 * 86400,
    min_interval_seconds: float = 24 * 3600,
) -> bool:
    """上次人工复盘 last_retrospective 早于 3 天，且距上次自动复盘超过 24h 时运行。

    2026-09-06 评分体检（ADR-0376 L1）解鸡生蛋死锁：旧版 `if not _RETRO_STATE.exists():
    return False`——而 state 文件本身只有自动复盘跑过才会诞生 → 一旦从未复盘就永不触发，
    evo_* 8 节点永久 blind、evolution 链覆盖度 11%。现缺文件=“确实需要首次复盘”，
    仅用一个产物 mtime 节流阀防同一天重复跑 LLM。
    """
    if not _RETRO_STATE.exists():
        return not _recent_run_within(min_interval_seconds)
    try:
        data = json.loads(_RETRO_STATE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        return False

    now = datetime.now(timezone.utc)
    last_auto = _parse_iso(data.get("last_auto_retrospective_at"))
    if last_auto and (now - last_auto).total_seconds() < min_interval_seconds:
        return False

    last_human = _parse_iso(data.get("last_retrospective"))
    if last_human and (now - last_human).total_seconds() < stale_human_seconds:
        return False

    # 无人工时间戳时：文件 mtime 超过 stale 窗口也触发
    if not last_human:
        import time as _time

        age_sec = _time.time() - _RETRO_STATE.stat().st_mtime
        if age_sec < stale_human_seconds:
            return False

    return True
