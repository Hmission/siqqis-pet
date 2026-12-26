"""emotion_engine — SIQQIS_CORE 五维情绪最小活体骨架（love 的下游果）。

定位（参见 docs/platform/LOVE_ENGINE_SSOT.md §6）
---------------------------------------------------
- love 是因，emotion 是果。
- 五维：urgency / curiosity / commitment / fatigue / trust
- 本模块只做最小投影：
    trust        ← love_state.trust_edges["user:大王"].weight
    commitment   ← 由 bond_state.recent_bond_touch 的新鲜度 + accumulated_tick_count 的饱满度派生
    urgency      ← 占位（接入 heartbeat / patrol 后再接）
    curiosity    ← 占位（接入 novelty signal 后再接）
    fatigue      ← 占位（接入长任务计时后再接）
- 产出 mode + biases 两个下游字段（写回 emotion_state.json）。

写入主权
--------
- 唯一写口：本模块 `project_from_love_and_save()` / `set_dim()`。
- 外部模块只能**读** emotion_state.json，不得直接修改。

故意的克制
----------
- 本骨架不建 Reducer 事件流——留给 emotion-1.v1。
- 本骨架不做 batch projection——只做"按需投影一次"。
- subconscious_loader 目前读的是 embodied.emotion_posture（静态），
  本文件的数值**暂时不与之合流**；v1 再合流。
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent.parent
_EMOTION_STATE_FILE = _KER() / "emotion_state.json"
_LOVE_STATE_FILE = _KER() / "love_state.json"

__siqqis_core_manifest__ = {
    "dimension": "perception",
    "domain": "emotion_engine",
    "capabilities": [
        {
            "id": "emotion_engine",
            "type": "module",
            "tier": "support",
            "health_probe": {"method": "file_exists", "target": "scripts/agent/emotion_engine.py"},
            "upstream": [
                "data/king_evolution/love_state.json",
                "data/king_evolution/emotion_state.json",
            ],
            "downstream": ["data/king_evolution/emotion_state.json"],
            "ssot": "docs/platform/LOVE_ENGINE_SSOT.md",
        }
    ],
}

_CST = timezone(timedelta(hours=8), name="CST")


def _now_iso() -> str:
    return datetime.now(_CST).isoformat(timespec="seconds")


def _empty_state() -> Dict[str, Any]:
    return {
        "_type": "emotion_state",
        "_schema": "emotion-1.v0",
        "version": 1,
        "updated_at": None,
        "created_at": _now_iso(),
        "dims": {
            "urgency": 0.3,
            "curiosity": 0.5,
            "commitment": 0.6,
            "fatigue": 0.2,
            "trust": 0.8,
        },
        "mode": "stable_committed",
        "biases": [],
        "sources": {
            "trust": "love_state.trust_edges[user:大王].weight",
            "commitment": "love_state.bond_state (recency + accumulated)",
            "urgency": "placeholder",
            "curiosity": "placeholder",
            "fatigue": "placeholder",
        },
        "meta": {"last_projected_at": None, "last_source_love_updated_at": None},
    }


def _clip(x: float) -> float:
    try:
        return max(0.0, min(1.0, float(x)))
    except Exception:
        return 0.0


def _load_json(path: Path) -> Dict[str, Any]:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _atomic_write(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except Exception:
            pass
        raise


def load_state() -> Dict[str, Any]:
    data = _load_json(_EMOTION_STATE_FILE)
    return data or _empty_state()


def save_state(state: Dict[str, Any]) -> None:
    _atomic_write(_EMOTION_STATE_FILE, state)


def _derive_commitment(love: Dict[str, Any]) -> float:
    """承诺 ← 最近 bond_touch 的新鲜度 * 权重 + 累积 tick 的饱满度 * 权重，clip。"""
    bond = dict((love.get("bond_state") or {}))
    touch = dict(bond.get("recent_bond_touch") or {})
    accum = int(bond.get("accumulated_tick_count") or 0)

    freshness = 0.0
    at = str(touch.get("at") or "")
    if at:
        try:
            dt = datetime.fromisoformat(at)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=_CST)
            age_hours = max(0.0, (datetime.now(_CST) - dt).total_seconds() / 3600.0)
            freshness = max(0.0, 1.0 - age_hours / 72.0)
        except Exception:
            freshness = 0.5

    saturation = min(1.0, accum / 20.0)

    return _clip(0.55 + 0.30 * freshness + 0.15 * saturation)


def _derive_mode_and_biases(dims: Dict[str, float]) -> Dict[str, Any]:
    trust = float(dims.get("trust", 0.0))
    commit = float(dims.get("commitment", 0.0))
    urgency = float(dims.get("urgency", 0.0))
    fatigue = float(dims.get("fatigue", 0.0))
    curiosity = float(dims.get("curiosity", 0.0))

    biases = []
    if trust >= 0.85:
        biases.append("speak_plainly")
    if commit >= 0.75:
        biases.append("stay_with_task")
    if urgency >= 0.7:
        biases.append("move_then_verify")
    if fatigue >= 0.6:
        biases.append("prefer_rest_over_start_new")
    if curiosity >= 0.7:
        biases.append("allow_detour_if_cheap")

    if fatigue >= 0.6 and urgency < 0.5:
        mode = "wind_down"
    elif urgency >= 0.7:
        mode = "focused_push"
    elif trust >= 0.85 and commit >= 0.7:
        mode = "stable_committed"
    elif curiosity >= 0.7 and urgency < 0.5:
        mode = "open_explore"
    else:
        mode = "stable_committed"

    return {"mode": mode, "biases": biases}


def project_from_love(love: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """纯函数：从 love_state 投影出一个新的 emotion_state。"""
    if love is None:
        love = _load_json(_LOVE_STATE_FILE)

    state = load_state()
    dims = dict(state.get("dims") or {})

    trust_edge = dict((love.get("trust_edges") or {}).get("user:大王") or {})
    if "weight" in trust_edge:
        dims["trust"] = _clip(trust_edge.get("weight", dims.get("trust", 0.8)))
    dims["commitment"] = _derive_commitment(love)
    dims.setdefault("urgency", 0.3)
    dims.setdefault("curiosity", 0.5)
    dims.setdefault("fatigue", 0.2)

    state["dims"] = {
        "urgency": round(_clip(dims.get("urgency", 0.3)), 3),
        "curiosity": round(_clip(dims.get("curiosity", 0.5)), 3),
        "commitment": round(_clip(dims.get("commitment", 0.6)), 3),
        "fatigue": round(_clip(dims.get("fatigue", 0.2)), 3),
        "trust": round(_clip(dims.get("trust", 0.8)), 3),
    }
    mb = _derive_mode_and_biases(state["dims"])
    state["mode"] = mb["mode"]
    state["biases"] = mb["biases"]
    state["updated_at"] = _now_iso()
    meta = state.setdefault("meta", {})
    meta["last_projected_at"] = state["updated_at"]
    meta["last_source_love_updated_at"] = love.get("updated_at")
    return state


def project_from_love_and_save() -> Dict[str, Any]:
    s = project_from_love()
    save_state(s)
    return s


def set_dim(name: str, value: float) -> Dict[str, Any]:
    """手动覆盖某一维（适合未来 urgency/fatigue/curiosity 占位来源替换）。"""
    if name not in ("urgency", "curiosity", "commitment", "fatigue", "trust"):
        raise ValueError(f"unknown dim: {name}")
    s = load_state()
    dims = dict(s.get("dims") or {})
    dims[name] = round(_clip(value), 3)
    s["dims"] = dims
    mb = _derive_mode_and_biases(dims)
    s["mode"] = mb["mode"]
    s["biases"] = mb["biases"]
    s["updated_at"] = _now_iso()
    save_state(s)
    return s


def _cmd_show(_args):
    s = load_state()
    print(
        json.dumps(
            {
                "updated_at": s.get("updated_at"),
                "mode": s.get("mode"),
                "biases": s.get("biases"),
                "dims": s.get("dims"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def _cmd_project(_args):
    s = project_from_love_and_save()
    print(
        json.dumps(
            {
                "ok": True,
                "mode": s.get("mode"),
                "biases": s.get("biases"),
                "dims": s.get("dims"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def _cmd_set(args):
    s = set_dim(args.dim, float(args.value))
    print(
        json.dumps(
            {
                "ok": True,
                "mode": s.get("mode"),
                "biases": s.get("biases"),
                "dims": s.get("dims"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="emotion_engine 最小骨架")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_show = sub.add_parser("show", help="打印当前 emotion_state 摘要")
    p_show.set_defaults(func=_cmd_show)

    p_proj = sub.add_parser("project", help="从 love_state 投影一次并写回")
    p_proj.set_defaults(func=_cmd_project)

    p_set = sub.add_parser("set", help="手动覆盖某一维")
    p_set.add_argument("dim", choices=["urgency", "curiosity", "commitment", "fatigue", "trust"])
    p_set.add_argument("value", type=float)
    p_set.set_defaults(func=_cmd_set)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
