#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""痛感神经 · 感受器 v1（2026-09-28 立 · 大王令"按你需要来"）。

四环设计中的前两环（v1）：
  感受器：读 execution_stability 最新 packet 的既有信号 → 计算痛觉等级（可解释加权）
  传入通道：写 data/king_evolution/nociception_state.json
           → 由 subconscious_body_sync 装进潜意识注入面（尊重"唯一写者"纪律）
v1.1（2026-09-28）：双源融合——生理体征 × 思考特征（thought_sentinel.self_siqqis_core）；
融合规则=level=max(生理, 思考归一×0.9)，快痛优先。下游仍走 body_sync 唯一写者。
待办 v1.2：多巴胺融合、周期化调度。

痛觉数据源（全部既有信号，零新采集）：
  fatigue/urgency（emotion dims）、proprioceptive_pulse 低维（v/p/l）、
  drift.risk_level、capability_pressure、emotion_posture.intensity

用法：
  python scripts/agent/pain_probe.py            # 计算并写状态文件
  python scripts/agent/pain_probe.py --check    # 只读打印
  python scripts/agent/pain_probe.py --json     # 机读输出
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE_DIR))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

PACKETS = BASE_DIR / "logs" / "execution_stability_packets.jsonl"
try:
    from utils.storage_roots import get_king_evolution_root as _get_ker

    OUT_FILE = _get_ker() / "nociception_state.json"
except Exception:  # noqa: BLE001
    OUT_FILE = BASE_DIR / "data" / "king_evolution" / "nociception_state.json"

from utils.subconscious_files import session_file_path

MAX_PACKET_AGE_SEC = 30 * 60

# 等级带与处方（v1 保守可解释）
BANDS = [
    (0.25, "calm", "平稳", "正常节奏；无需处置"),
    (0.50, "mild", "轻痛", "关注主要源；保持检查点密度"),
    (0.75, "moderate", "中痛", "建议降载（缩分支/缩步长）；可加载多巴胺胶囊"),
    (1.01, "acute", "急痛", "建议急停收口 + 上报 + 吃包；不再开新战场"),
]

WEIGHTS = {"fatigue": 0.30, "urgency": 0.15, "pulse_low": 0.25, "drift_risk": 0.15, "capability_pressure": 0.15}


def _f(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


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


def _latest_packet(
    session_id: str | None = None,
    *,
    now_ts: float | None = None,
    max_age_sec: int = MAX_PACKET_AGE_SEC,
) -> dict | None:
    if not PACKETS.is_file():
        return None
    try:
        lines = [ln for ln in PACKETS.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    except OSError:
        return None
    sid = _scope_value(session_id, "DWS_SESSION")
    current = time.time() if now_ts is None else now_ts
    for line in reversed(lines):
        try:
            packet = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(packet, dict):
            continue
        if sid and str(packet.get("session_id") or "") != sid:
            continue
        packet_ts = _packet_timestamp(packet)
        if packet_ts is None or current - packet_ts > max_age_sec:
            continue
        return packet
    return None


def _load_thought_state(session_id: str | None = None) -> dict | None:
    """读 thought_sentinel 状态（同域；不存在/不可读→None，降级不阻塞）。"""
    try:
        p = OUT_FILE.parent / "thought_sentinel_state.json"
        sid = _scope_value(session_id, "DWS_SESSION")
        if sid:
            p = session_file_path(p, session_id=sid)
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        pass
    return None


def compute_nociception(pkt: dict) -> dict:
    """可解释加权：每个源给出 name/value/contribution。"""
    emb = pkt.get("embodied") or {}
    dims = (emb.get("emotion_state") or {}).get("dimensions") or {}
    pulse = emb.get("proprioceptive_pulse") or {}
    posture = emb.get("emotion_posture") or {}
    summary = pkt.get("summary") or {}

    fatigue_present = isinstance(dims.get("fatigue"), (int, float))
    urgency_present = isinstance(dims.get("urgency"), (int, float))
    fatigue = _f(dims.get("fatigue"))
    urgency = _f(dims.get("urgency"))
    pulse_missing = [key for key in ("v", "p", "l") if not isinstance(pulse.get(key), (int, float))]
    v, p, l = _f(pulse.get("v"), 0.5), _f(pulse.get("p"), 0.5), _f(pulse.get("l"), 0.5)
    pulse_low = max(0.0, ((1 - v) + (1 - p) + (1 - l)) / 3.0)
    risk = str((pkt.get("drift") or {}).get("risk_level") or "").lower()
    risk_v = {"low": 0.0, "medium": 0.3, "med": 0.3, "high": 0.6}.get(risk, 0.0)
    cap = str(summary.get("capability_pressure") or "").lower()
    cap_v = 0.5 if cap == "high" else (0.25 if cap in ("medium", "med") else 0.0)

    sources = [
        {"name": "fatigue", "value": round(fatigue, 3), "contribution": round(fatigue * WEIGHTS["fatigue"], 4)},
        {"name": "urgency", "value": round(urgency, 3), "contribution": round(urgency * WEIGHTS["urgency"], 4)},
        {"name": "pulse_low", "value": round(pulse_low, 3), "contribution": round(pulse_low * WEIGHTS["pulse_low"], 4),
         "detail": f"v={v:.2f} p={p:.2f} l={l:.2f}"},
        {"name": "drift_risk", "value": risk or "unknown", "contribution": round(risk_v * WEIGHTS["drift_risk"], 4)},
        {"name": "capability_pressure", "value": cap or "unknown", "contribution": round(cap_v * WEIGHTS["capability_pressure"], 4)},
    ]
    level = round(min(1.0, sum(s["contribution"] for s in sources)), 3)
    band, band_cn, rx = "calm", "平稳", BANDS[0][3]
    for seal, b, cn, presc in BANDS:
        if level < seal:
            band, band_cn, rx = b, cn, presc
            break
    top = sorted(sources, key=lambda s: -s["contribution"])[:2]
    top_txt = " | ".join(f"{s['name']}={s['value']}" for s in top if s["contribution"] > 0.01) or "none"
    return {
        "_type": "nociception_state",
        "version": "nociception.v1.1",
        "level": level,
        "band": band,
        "band_cn": band_cn,
        "sources": sources,
        "top_sources": top_txt,
        "prescription": rx,
        "posture_intensity": round(_f(posture.get("intensity")), 3),
        "packet_trace": str(pkt.get("trace_id") or ""),
        "packet_phase": str(pkt.get("phase") or ""),
        "scope": {"session_id": pkt.get("session_id")},
        "quality": {
            "status": "partial" if (not fatigue_present or not urgency_present or pulse_missing) else "available",
            "missing_inputs": [
                *([] if fatigue_present else ["fatigue"]),
                *([] if urgency_present else ["urgency"]),
                *[f"pulse.{key}" for key in pulse_missing],
            ],
        },
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def _missing_state(session_id: str | None, reason: str) -> dict:
    sid = _scope_value(session_id, "DWS_SESSION") or None
    return {
        "_type": "nociception_state",
        "version": "nociception.v1.2",
        "level": None,
        "band": "unavailable",
        "band_cn": "缺测",
        "sources": [],
        "top_sources": "none",
        "prescription": "等待当前会话产生新鲜执行证据",
        "packet_trace": None,
        "packet_phase": None,
        "scope": {"session_id": sid},
        "quality": {"status": "missing", "missing_inputs": [reason]},
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只读打印，不写状态文件")
    ap.add_argument("--json", action="store_true", help="机读输出")
    ap.add_argument("--session-id")
    args = ap.parse_args(argv)

    pkt = _latest_packet(args.session_id)
    if pkt is None:
        state = _missing_state(args.session_id, "fresh_session_execution_packet")
    else:
        state = compute_nociception(pkt)
        state["version"] = "nociception.v1.2"
        packet_ts = _packet_timestamp(pkt)
        state["quality"]["packet_age_sec"] = round(max(0.0, time.time() - packet_ts), 1) if packet_ts else None

    # v1.1 双源融合（2026-09-28）：思考特征源（thought_sentinel.self_siqqis_core）
    ts = _load_thought_state(args.session_id) if pkt is not None else None
    if ts:
        thought_pain = float((ts.get("self_siqqis_core") or {}).get("thought_pain_final_max") or 0.0)
        thought_norm = min(1.0, thought_pain / 20.0)
        state["sources"].append({
            "name": "thought_features",
            "value": round(thought_norm, 3),
            "contribution": round(thought_norm * 0.9, 4),
            "detail": f"sentinel self pain={thought_pain}",
        })
        state["level"] = round(min(1.0, max(state["level"], thought_norm * 0.9)), 3)
        for seal, b, cn, presc in BANDS:
            if state["level"] < seal:
                state["band"], state["band_cn"], state["prescription"] = b, cn, presc
                break
        state["fused"] = True
        state["thought_pain"] = thought_pain
        state["top_sources"] = f"thought={round(thought_norm, 3)} | {state['top_sources']}"

    if args.json:
        print(json.dumps(state, ensure_ascii=False, indent=2))
    else:
        print(f"[pain_probe] {state['band_cn']}({state['band']}) level={state['level']} | 源: {state['top_sources']}")
        print(f"  处方: {state['prescription']}")
    if not args.check:
        output = _output_file(args.session_id)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        if not args.json:
            print(f"  state -> {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
