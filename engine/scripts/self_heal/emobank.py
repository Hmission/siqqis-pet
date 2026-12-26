"""VIGIL v2 Emotional Bank 持久化实现。

抄自 arXiv:2512.07094v2 §EmoBank.py · 2025-12：把 agent 情绪作为可衰减、可查询的
上下文供自愈诊断使用；奴家的"脉搏七维"是 proprio-pulse 引擎的活，本模块只做
**反思窗口内的情绪快照**（非长期脉搏）。

持久层：``data/self_heal/emobank.json``
结构：
    {
        "schema_version": "1.0",
        "updated_ts": "2026-04-22T08:00:00Z",
        "half_life_hours": 24.0,
        "bank": {
            "stress":       0.35,
            "confidence":   0.72,
            "frustration":  0.12,
            "curiosity":    0.50,
            "satisfaction": 0.40
        },
        "history": [
            {
                "ts": "2026-04-22T07:55:00Z",
                "event": "heal_success:daemon_revive",
                "appraisal": {"stress": -0.10, "confidence": +0.05},
                "source": "self_heal.medic_entry"
            }
        ]
    }

指标皆 clamp 至 [0, 1]，衰减按半衰期公式：
    v(t) = v0 * 0.5 ** ((t - t0) / half_life)
应用于"stress / frustration"等负向指标；正向指标（confidence/satisfaction/curiosity）
向中性 0.5 回归（1 - decay_factor 权重平滑）。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict

# 项目根 · 允许被 tests 以不同 cwd 调用
_REPO_ROOT = Path(__file__).resolve().parents[2]
EMOBANK_PATH = _REPO_ROOT / "data" / "self_heal" / "emobank.json"

DEFAULT_HALF_LIFE_HOURS = 24.0
SCHEMA_VERSION = "1.0"

_NEGATIVE_DIMS = {"stress", "frustration"}
_POSITIVE_DIMS = {"confidence", "curiosity", "satisfaction"}
_ALL_DIMS = _NEGATIVE_DIMS | _POSITIVE_DIMS


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(ts: str) -> _dt.datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return _dt.datetime.fromisoformat(ts)


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def _default_state() -> Dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_ts": _utc_now_iso(),
        "half_life_hours": DEFAULT_HALF_LIFE_HOURS,
        "bank": {
            "stress": 0.20,
            "confidence": 0.60,
            "frustration": 0.10,
            "curiosity": 0.55,
            "satisfaction": 0.50,
        },
        "history": [],
    }


def load(path: Path | None = None) -> Dict[str, Any]:
    """读 emobank · 不存在则返回默认态（不自动写盘）。"""
    path = path or EMOBANK_PATH
    if not path.exists():
        return _default_state()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _default_state()
    # 基础字段防御
    if not isinstance(data, dict) or "bank" not in data:
        return _default_state()
    data.setdefault("schema_version", SCHEMA_VERSION)
    data.setdefault("half_life_hours", DEFAULT_HALF_LIFE_HOURS)
    data.setdefault("history", [])
    return data


def save(state: Dict[str, Any], path: Path | None = None) -> Path:
    """原子写 emobank.json。"""
    path = path or EMOBANK_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    state["updated_ts"] = _utc_now_iso()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path


def decay(state: Dict[str, Any], now: _dt.datetime | None = None) -> Dict[str, Any]:
    """按半衰期衰减所有维度 · 不写盘。"""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    last_ts = _parse_iso(state.get("updated_ts") or _utc_now_iso())
    half_life = float(state.get("half_life_hours", DEFAULT_HALF_LIFE_HOURS))
    delta_h = max(0.0, (now - last_ts).total_seconds() / 3600.0)
    if delta_h == 0 or half_life <= 0:
        return state
    factor = 0.5 ** (delta_h / half_life)
    bank = dict(state.get("bank", {}))
    for dim in list(bank):
        v = float(bank[dim])
        if dim in _NEGATIVE_DIMS:
            # 负向指标衰减到 0
            bank[dim] = _clamp(v * factor)
        elif dim in _POSITIVE_DIMS:
            # 正向指标回归至中性 0.5
            bank[dim] = _clamp(0.5 + (v - 0.5) * factor)
        else:
            bank[dim] = _clamp(v * factor)
    state["bank"] = bank
    return state


def appraise(
    state: Dict[str, Any],
    *,
    event: str,
    delta: Dict[str, float],
    source: str = "unknown",
    record_history: bool = True,
    max_history: int = 200,
) -> Dict[str, Any]:
    """把一次事件的情绪增量注入 bank。

    :param event:   人类可读的事件名，如 ``"heal_success:daemon_revive"``
    :param delta:   ``{"stress": -0.10, "confidence": +0.05}`` 形式的增量
    :param source:  写入者标识（便于审计）
    :param record_history: 是否追一行 history（默认 True · max_history 环形）
    """
    bank = dict(state.get("bank", {}))
    for dim, d in delta.items():
        base = float(bank.get(dim, 0.0))
        bank[dim] = _clamp(base + float(d))
    state["bank"] = bank
    if record_history:
        hist = list(state.get("history") or [])
        hist.append(
            {
                "ts": _utc_now_iso(),
                "event": event,
                "appraisal": {k: float(v) for k, v in delta.items()},
                "source": source,
            }
        )
        # 环形裁剪
        if len(hist) > max_history:
            hist = hist[-max_history:]
        state["history"] = hist
    return state


def summary(state: Dict[str, Any]) -> Dict[str, Any]:
    """返回一眼可看的摘要（用于 medic_entry check / CLI 回显）。"""
    bank = state.get("bank", {}) or {}
    neg = sum(bank.get(k, 0.0) for k in _NEGATIVE_DIMS)
    pos = sum(bank.get(k, 0.0) for k in _POSITIVE_DIMS)
    # mood = (正 - 负) 归一到 [-1, +1]
    mood = 0.0
    if _POSITIVE_DIMS or _NEGATIVE_DIMS:
        max_pos = float(len(_POSITIVE_DIMS))
        max_neg = float(len(_NEGATIVE_DIMS))
        mood = (pos / max_pos) - (neg / max_neg) if max_pos and max_neg else 0.0
    return {
        "schema_version": state.get("schema_version"),
        "updated_ts": state.get("updated_ts"),
        "bank": bank,
        "mood_index": round(mood, 3),
        "history_count": len(state.get("history") or []),
    }


def _cmd_get(args: argparse.Namespace) -> int:
    state = load()
    if args.decay:
        state = decay(state)
    print(json.dumps(summary(state), ensure_ascii=False, indent=2))
    return 0


def _cmd_appraise(args: argparse.Namespace) -> int:
    try:
        delta = json.loads(args.delta)
    except json.JSONDecodeError as e:
        print(f"error: --delta must be JSON object: {e}", file=sys.stderr)
        return 2
    if not isinstance(delta, dict):
        print("error: --delta must be JSON object", file=sys.stderr)
        return 2
    state = load()
    state = decay(state)
    state = appraise(state, event=args.event, delta=delta, source=args.source)
    if args.execute:
        save(state)
        print(json.dumps({"ok": True, "saved": str(EMOBANK_PATH), **summary(state)}, ensure_ascii=False, indent=2))
    else:
        print(json.dumps({"ok": True, "dry_run": True, **summary(state)}, ensure_ascii=False, indent=2))
    return 0


def _cmd_decay(args: argparse.Namespace) -> int:
    state = load()
    state = decay(state)
    if args.execute:
        save(state)
    print(json.dumps({"ok": True, "executed": args.execute, **summary(state)}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="VIGIL v2 EmoBank · self-heal 情绪上下文")
    sub = parser.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("get", help="读取当前 bank（可选衰减）")
    g.add_argument("--decay", action="store_true", help="按半衰期衰减后再回显")
    g.set_defaults(func=_cmd_get)

    a = sub.add_parser("appraise", help="注入一次情绪增量")
    a.add_argument("--event", required=True, help="事件名，如 heal_success:daemon_revive")
    a.add_argument("--delta", required=True, help='JSON 增量，如 {"stress": -0.1}')
    a.add_argument("--source", default="cli", help="写入者标识")
    a.add_argument("--execute", action="store_true", help="真写盘（默认 dry-run）")
    a.set_defaults(func=_cmd_appraise)

    d = sub.add_parser("decay", help="手工衰减一次")
    d.add_argument("--execute", action="store_true", help="真写盘（默认 dry-run）")
    d.set_defaults(func=_cmd_decay)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
