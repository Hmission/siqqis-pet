#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""体感扩展探针 soma_probe v1（2026-09-28 立 · 大王令"接吧，积极信号很重要"）。

身体三感补齐 + 积极信号（士气）：
  sleepiness（睡意）：时段（深夜）×窗口工作量×活力余裕（fatigue 维度为死数据，不采用）
  hunger（饥饿）：今日 token 消耗 / 近 7 日均值（model_usage.jsonl）
  morale（士气·积极信号）：成就（validation passed 证据）×满足（pulse g/s/p）×认可（大王正向词）
    —— morale 低谷时输出"成就回灌清单"（最近成功闭环），支持自我激励。

输出：data/king_evolution/soma_state.json（由 subconscious_body_sync 装入注入面 ## soma 节）
用法：
  python scripts/agent/soma_probe.py            # 计算并写状态
  python scripts/agent/soma_probe.py --check    # 只读打印
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE_DIR))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

PACKETS = BASE_DIR / "logs" / "execution_stability_packets.jsonl"
MODEL_USAGE = BASE_DIR / "data" / "model_usage_unified.jsonl"
ACTIVE_SNAPSHOT = BASE_DIR / "data" / "session_context" / "active_snapshot.json"
TRANSCRIPT_ROOTS = (BASE_DIR / "agent-transcripts",)
MAX_PACKET_AGE_SEC = 30 * 60

from utils.model_usage_metrics import summarize_model_usage
from utils.subconscious_files import session_file_path

try:
    from utils.storage_roots import get_king_evolution_root as _get_ker

    OUT_FILE = _get_ker() / "soma_state.json"
except Exception:  # noqa: BLE001
    OUT_FILE = BASE_DIR / "data" / "king_evolution" / "soma_state.json"

RECOGNITION_LEXICON = [
    "厉害", "不错", "很好", "好样", "漂亮", "优秀", "太棒", "很棒", "干得好",
    "做得好", "辛苦", "谢谢", "赞", "了不起",
]


def _clamp(x: float) -> float:
    return round(max(0.0, min(1.0, x)), 3)


def _scope_value(explicit: str | None, env_name: str) -> str:
    return str(explicit if explicit is not None else os.environ.get(env_name, "")).strip()


def _output_file(session_id: str | None = None) -> Path:
    sid = _scope_value(session_id, "DWS_SESSION")
    return session_file_path(OUT_FILE, session_id=sid) if sid else OUT_FILE


def _packet_timestamp(packet: dict) -> float | None:
    raw = packet.get("ts") or packet.get("timestamp")
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def _read_packet_tail(
    n: int = 200,
    *,
    session_id: str | None = None,
    now_ts: float | None = None,
    max_age_sec: int = MAX_PACKET_AGE_SEC,
) -> list[dict]:
    if not PACKETS.is_file():
        return []
    lines = [ln for ln in PACKETS.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    sid = _scope_value(session_id, "DWS_SESSION")
    current = datetime.now(timezone.utc).timestamp() if now_ts is None else now_ts
    out: list[dict] = []
    for ln in reversed(lines):
        try:
            packet = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if not isinstance(packet, dict):
            continue
        if sid and str(packet.get("session_id") or "") != sid:
            continue
        packet_ts = _packet_timestamp(packet)
        if packet_ts is None or current - packet_ts > max_age_sec:
            continue
        out.append(packet)
        if len(out) >= n:
            break
    out.reverse()
    return out


def _read_session_snapshot(session_id: str | None = None) -> tuple[dict, Path]:
    sid = _scope_value(session_id, "DWS_SESSION")
    path = session_file_path(ACTIVE_SNAPSHOT, session_id=sid) if sid else ACTIVE_SNAPSHOT
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return (data if isinstance(data, dict) else {}), path
    except (OSError, json.JSONDecodeError):
        return {}, path


def _sleepiness(session_id: str | None = None, now: datetime | None = None) -> dict:
    current = now or datetime.now().astimezone()
    hour = current.hour
    if hour >= 23 or hour < 6:
        phase = 1.0
    elif hour < 7:
        phase = 0.6
    elif hour >= 20:
        phase = 0.4
    else:
        phase = 0.1

    pkts = _read_packet_tail(3, session_id=session_id, now_ts=current.timestamp())
    v: float | None = None
    l: float | None = None
    if pkts:
        pulse = (pkts[-1].get("embodied") or {}).get("proprioceptive_pulse") or {}
        try:
            if isinstance(pulse.get("v"), (int, float)):
                v = float(pulse["v"])
            if isinstance(pulse.get("l"), (int, float)):
                l = float(pulse["l"])
        except (TypeError, ValueError):
            pass
    low_energy = 1.0 - (v + l) / 2.0 if v is not None and l is not None else None

    snapshot, snapshot_path = _read_session_snapshot(session_id)
    workload = snapshot.get("ctx_utilization")
    if not isinstance(workload, (int, float)):
        workload = snapshot.get("ctx_used_ratio")
    if isinstance(workload, (int, float)):
        workload = max(0.0, min(1.0, float(workload)))
    else:
        workload = None

    weighted = [(phase, 0.5)]
    missing_inputs: list[str] = []
    if low_energy is None:
        missing_inputs.append("fresh_session_pulse.v_l")
    else:
        weighted.append((low_energy, 0.3))
    if workload is None:
        missing_inputs.append("ctx_utilization")
    else:
        weighted.append((workload, 0.2))
    level = _clamp(sum(value * weight for value, weight in weighted) / sum(weight for _, weight in weighted))
    if level < 0.4:
        band, rx = "精神", "正常节奏"
    elif level < 0.7:
        band, rx = "微倦", "留意收口点；保住检查点密度"
    else:
        band, rx = "困", "建议收尾交班（sleep_handoff），不再开新战场"
    return {
        "level": level,
        "band": band,
        "prescription": rx,
        "sources": {
            "phase": phase,
            "low_energy": round(low_energy, 3) if low_energy is not None else None,
            "workload": round(workload, 3) if workload is not None else None,
            "hour": hour,
            "snapshot": str(snapshot_path),
        },
        "quality": {"status": "partial" if missing_inputs else "available", "missing_inputs": missing_inputs},
    }


def _hunger(
    session_id: str | None = None,
    host: str | None = None,
    now: datetime | None = None,
) -> dict:
    sid = _scope_value(session_id, "DWS_SESSION") or None
    host_id = _scope_value(host, "SIQQIS_HOST") or None
    usage = summarize_model_usage(MODEL_USAGE, now=now, session_id=sid, host=host_id)
    today_tok = int(usage["today_tokens"])
    baseline = int(usage["baseline_avg"])
    if baseline <= 0:
        return {
            "level": None,
            "band": "无基线",
            "prescription": "等待当前会话积累完整的历史用量",
            "sources": {
                "today_tokens": today_tok,
                "baseline_avg": baseline,
                "ratio": None,
                "baseline_days": usage["baseline_days"],
                "coverage": usage["coverage"],
            },
            "quality": {"status": "missing", "missing_inputs": ["previous_7_calendar_days"]},
        }
    ratio = today_tok / baseline
    level = _clamp((ratio - 0.8) / 1.2)
    if level < 0.5:
        band, rx = "粮足", "正常消耗"
    elif level < 0.8:
        band, rx = "偏饿", "省着点：少开重活，优先关键任务"
    else:
        band, rx = "饥", "勒紧：只做关键链；考虑向大王申请加粮"
    return {
        "level": level,
        "band": band,
        "prescription": rx,
        "sources": {
            "today_tokens": today_tok,
            "baseline_avg": baseline,
            "ratio": round(ratio, 3),
            "baseline_days": usage["baseline_days"],
            "coverage": usage["coverage"],
        },
        "quality": {"status": usage["coverage"]["status"], "missing_inputs": []},
    }


def _recognition_hits(hours: int = 48, session_id: str | None = None) -> dict:
    """Count positive user words only in records explicitly owned by this session."""
    sid = _scope_value(session_id, "DWS_SESSION")
    if not sid:
        return {"hits": None, "scoped_user_rows": 0, "quality": "missing", "reason": "session_id_missing"}
    cutoff = datetime.now().timestamp() - hours * 3600
    hits = 0
    scoped_user_rows = 0
    for root in TRANSCRIPT_ROOTS:
        try:
            for f in root.rglob("*.jsonl"):
                try:
                    if f.stat().st_mtime < cutoff:
                        continue
                except OSError:
                    continue
                try:
                    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
                except OSError:
                    continue
                for ln in lines:
                    try:
                        rec = json.loads(ln)
                    except json.JSONDecodeError:
                        continue
                    record_session = str(
                        rec.get("dws_session") or rec.get("session_id") or rec.get("owner_session") or ""
                    )
                    if record_session != sid:
                        continue
                    if str(rec.get("role") or "") != "user":
                        continue
                    scoped_user_rows += 1
                    msg = rec.get("message") or {}
                    content = msg.get("content") if isinstance(msg, dict) else None
                    text = ""
                    if isinstance(content, list):
                        text = " ".join(b.get("text", "") for b in content if isinstance(b, dict))
                    elif isinstance(content, str):
                        text = content
                    for w in RECOGNITION_LEXICON:
                        hits += text.count(w)
        except OSError:
            continue
    return {
        "hits": hits if scoped_user_rows else None,
        "scoped_user_rows": scoped_user_rows,
        "quality": "available" if scoped_user_rows else "missing",
        "reason": None if scoped_user_rows else "no_session_scoped_transcript",
    }


def _morale(session_id: str | None = None) -> dict:
    pkts = _read_packet_tail(200, session_id=session_id)
    passed = 0
    achievements: list[str] = []
    seen_traces: set[str] = set()
    for p in pkts:
        val = (p.get("validation") or {})
        if str(val.get("status")) == "passed":
            tr = str(p.get("trace_id") or "")
            if tr and tr in seen_traces:
                continue
            if tr:
                seen_traces.add(tr)
            passed += 1
            if tr and len(achievements) < 8:
                achievements.append(f"{tr} ({p.get('agent_id') or '?'})")
    achievement = min(1.0, passed / 15.0) if pkts else None

    fulfillment_values: list[float] = []
    if pkts:
        pulse = (pkts[-1].get("embodied") or {}).get("proprioceptive_pulse") or {}
        for key in ("g", "s", "p"):
            value = pulse.get(key)
            if isinstance(value, (int, float)):
                fulfillment_values.append(max(0.0, min(1.0, float(value))))
    fulfillment = sum(fulfillment_values) / len(fulfillment_values) if fulfillment_values else None

    recognition_obs = _recognition_hits(session_id=session_id)
    recognition = (
        min(1.0, float(recognition_obs["hits"]) / 15.0)
        if isinstance(recognition_obs.get("hits"), (int, float))
        else None
    )

    components = [(achievement, 0.4), (fulfillment, 0.4), (recognition, 0.2)]
    available = [(value, weight) for value, weight in components if value is not None]
    level = _clamp(sum(value * weight for value, weight in available) / sum(weight for _, weight in available)) if available else None
    missing_inputs = [
        name
        for name, value in (("validated_achievements", achievement), ("pulse_g_s_p", fulfillment), ("recognition", recognition))
        if value is None
    ]
    if level is None:
        band, rx = "无数据", "等待当前会话产生可归因的士气证据"
    elif level >= 0.6:
        band, rx = "高涨", "士气高涨——乘胜追击，适合开关键战"
    elif level >= 0.4:
        band, rx = "平稳", "平稳推进"
    else:
        band, rx = "低落", "启动成就回灌：读一读 achievement_evidence（最近做成的事）"
    return {
        "level": level,
        "band": band,
        "prescription": rx,
        "sources": {
            "achievement": round(achievement, 3) if achievement is not None else None,
            "passed_count": passed,
            "fulfillment": round(fulfillment, 3) if fulfillment is not None else None,
            "recognition_hits": recognition_obs.get("hits"),
            "recognition": round(recognition, 3) if recognition is not None else None,
            "recognition_quality": recognition_obs,
        },
        "quality": {"status": "partial" if missing_inputs else "available", "missing_inputs": missing_inputs},
        "achievement_evidence": achievements,
    }


def build_soma_state(
    *,
    session_id: str | None = None,
    host: str | None = None,
    now: datetime | None = None,
) -> dict:
    sid = _scope_value(session_id, "DWS_SESSION") or None
    host_id = _scope_value(host, "SIQQIS_HOST") or None
    current = now or datetime.now(timezone.utc)
    return {
        "_type": "soma_state",
        "version": "soma.v2",
        "ts": current.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "scope": {"session_id": sid, "host": host_id},
        "sleepiness": _sleepiness(session_id=sid, now=current.astimezone()),
        "hunger": _hunger(session_id=sid, host=host_id, now=current),
        "morale": _morale(session_id=sid),
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--session-id")
    ap.add_argument("--host")
    args = ap.parse_args(argv)

    state = build_soma_state(session_id=args.session_id, host=args.host)
    s, h, m = state["sleepiness"], state["hunger"], state["morale"]
    if args.json:
        print(json.dumps(state, ensure_ascii=False, indent=2))
    else:
        print(f"[soma] 睡意 {s['level']} [{s['band']}] | 饥饿 {h['level']} [{h['band']}] | 士气 {m['level']} [{m['band']}]")
        print(f"  睡意源: {s['sources']}")
        print(f"  饥饿源: {h['sources']}")
        print(f"  士气源: {m['sources']}")

    if not args.check:
        output = _output_file(args.session_id)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        if not args.json:
            print(f"  state -> {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
