"""攻性防壁 · v1.4 · G32 · verdict_v2 分布漂移（对称 KL）

只读 `data/firewall/detection_correlation/history.jsonl` · **永不**改 verdict_v2 · **永不**回流合判。

将最近 `window` 条记录均分为前半 / 后半 · 在 4 档直方图上算对称 KL（加 Laplace 平滑）·
`symmetric_kl > warn_threshold` 时标 `alerted=True`（仅观测 · Guardian 日报可引用）。

CLI:
  python -m scripts.firewall.predictive_drift_kl --json
  python -m scripts.firewall.predictive_drift_kl --json --persist
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import sys
from pathlib import Path
from typing import Any, Iterable

_ROOT = Path(__file__).resolve().parents[2]
_HISTORY = _ROOT / "data" / "firewall" / "detection_correlation" / "history.jsonl"
_OUT_DIR = _ROOT / "data" / "firewall" / "predictive_drift"
_LATEST = _OUT_DIR / "latest.json"

_RANK_ORDER = ("quiet", "watchful", "alarmed", "engaged")


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _read_jsonl(p: Path) -> Iterable[dict[str, Any]]:
    if not p.exists():
        return
    try:
        with p.open("r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except Exception:
                    continue
    except Exception:
        return


def _verdict_bucket(rec: dict[str, Any]) -> int | None:
    v = str(rec.get("verdict_v2") or "").strip().lower()
    if v in _RANK_ORDER:
        return _RANK_ORDER.index(v)
    rk = rec.get("verdict_v2_rank")
    try:
        i = int(rk)
        if 0 <= i < 4:
            return i
    except Exception:
        pass
    return None


def _hist(records: list[dict[str, Any]]) -> list[float]:
    c = [0, 0, 0, 0]
    for r in records:
        b = _verdict_bucket(r)
        if b is None:
            continue
        c[b] += 1
    eps = 1e-6
    s = sum(c) + 4 * eps
    return [(c[i] + eps) / s for i in range(4)]


def _kl(p: list[float], q: list[float]) -> float:
    tot = 0.0
    for i in range(4):
        tot += p[i] * math.log(p[i] / q[i], math.e)
    return tot


def symmetric_kl(p: list[float], q: list[float]) -> float:
    return 0.5 * (_kl(p, q) + _kl(q, p))


def evaluate(*, window: int = 40, warn_threshold: float = 0.35) -> dict[str, Any]:
    rows = [r for r in _read_jsonl(_HISTORY) if _verdict_bucket(r) is not None]
    n = len(rows)
    if n < 8:
        return {
            "computed_at": _now_iso(),
            "state": "skip",
            "reason": "insufficient_history",
            "records": n,
            "symmetric_kl": None,
            "alerted": False,
        }
    use = rows[-min(window, n) :]
    m = len(use)
    half = m // 2
    if half < 4:
        return {
            "computed_at": _now_iso(),
            "state": "skip",
            "reason": "window_too_small_after_split",
            "records": m,
            "symmetric_kl": None,
            "alerted": False,
        }
    a = use[:half]
    b = use[half:]
    p, q = _hist(a), _hist(b)
    skl = symmetric_kl(p, q)
    alerted = skl > warn_threshold
    return {
        "computed_at": _now_iso(),
        "state": "ok" if not alerted else "watch",
        "records": m,
        "split": {"first_n": len(a), "second_n": len(b)},
        "p_first": p,
        "p_second": q,
        "symmetric_kl": round(skl, 6),
        "warn_threshold": warn_threshold,
        "alerted": alerted,
        "policy_note": "KL 仅观测 · 绝不回流改 verdict_v2 · 绝不自动升档",
    }


def _persist(payload: dict[str, Any]) -> None:
    _OUT_DIR.mkdir(parents=True, exist_ok=True)
    _LATEST.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _cli() -> int:
    ap = argparse.ArgumentParser(description="G32 · predictive drift KL on verdict_v2 history")
    ap.add_argument("--window", type=int, default=40)
    ap.add_argument("--warn-threshold", type=float, default=0.35)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--persist", action="store_true")
    args = ap.parse_args()
    out = evaluate(window=args.window, warn_threshold=args.warn_threshold)
    if args.persist and out.get("symmetric_kl") is not None:
        _persist(out)
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"[predictive_drift_kl] state={out['state']} skl={out.get('symmetric_kl')} alerted={out.get('alerted')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
