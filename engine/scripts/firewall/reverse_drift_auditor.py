"""攻性防壁 · v1.4 · G34 · 反向 drift 观测审计（场景 42 / SOP §AS）

v1.3 设计：detector=quiet 且 verdict_v2=engaged **不算** G29 hard drift（合判灵敏是功能）。
本脚本只做**审计留痕**：扫描 `history.jsonl` 最近窗口 · 统计该模式出现次数 · 供大王复盘。

永不改 verdict_v2 · 永不写 attack_log 外向字段。

CLI:
  python -m scripts.firewall.reverse_drift_auditor --json
  python -m scripts.firewall.reverse_drift_auditor --json --persist --hours 168
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any, Iterable

_ROOT = Path(__file__).resolve().parents[2]
_HISTORY = _ROOT / "data" / "firewall" / "detection_correlation" / "history.jsonl"
_OUT_DIR = _ROOT / "data" / "firewall" / "drills" / "reverse_drift_audit"


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_ts(s: Any) -> _dt.datetime | None:
    if not isinstance(s, str):
        return None
    try:
        return _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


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


def audit(*, hours: int = 168) -> dict[str, Any]:
    now = _dt.datetime.now(_dt.timezone.utc)
    delta = _dt.timedelta(hours=max(1, int(hours)))
    reverse_hits = 0
    scanned = 0
    last_examples: list[dict[str, Any]] = []
    for rec in _read_jsonl(_HISTORY):
        ts = _parse_ts(rec.get("computed_at"))
        if ts is None or (now - ts) > delta:
            continue
        scanned += 1
        det = str(rec.get("detector_verdict") or "").strip().lower()
        v2 = str(rec.get("verdict_v2") or "").strip().lower()
        if det == "quiet" and v2 == "engaged":
            reverse_hits += 1
            if len(last_examples) < 5:
                last_examples.append(
                    {
                        "computed_at": rec.get("computed_at"),
                        "detector_verdict": det,
                        "verdict_v2": v2,
                        "catches": rec.get("catches"),
                        "catches_high": rec.get("catches_high"),
                    }
                )
    return {
        "computed_at": _now_iso(),
        "window_hours": int(hours),
        "records_scanned": scanned,
        "reverse_drift_pattern_count": reverse_hits,
        "interpretation": ("detector quiet + verdict_v2 engaged = 诱饵/物理证据主导合判 · v1.3 非 bug · 本审计仅计数"),
        "examples": last_examples,
        "related_adr": "docs/adr/ADR-0027-offensive-firewall-reverse-trace-drill.md",
        "sop": "docs/sop/OFFENSIVE_FIREWALL_SOP.md · 场景 AS · G34",
    }


def _persist(rep: dict[str, Any]) -> str | None:
    _OUT_DIR.mkdir(parents=True, exist_ok=True)
    ts = str(rep.get("computed_at") or _now_iso()).replace(":", "").replace("-", "")
    p = _OUT_DIR / f"{ts}.json"
    p.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        return str(p.relative_to(_ROOT)).replace("\\", "/")
    except ValueError:
        return str(p).replace("\\", "/")


def _cli() -> int:
    ap = argparse.ArgumentParser(description="G34 · reverse drift pattern audit")
    ap.add_argument("--hours", type=int, default=168)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--persist", action="store_true")
    args = ap.parse_args()
    rep = audit(hours=args.hours)
    if args.persist and int(rep.get("reverse_drift_pattern_count") or 0) > 0:
        rel = _persist(rep)
        rep["evidence_path"] = rel
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(
            f"[reverse_drift_auditor] scanned={rep['records_scanned']} "
            f"reverse_pattern={rep['reverse_drift_pattern_count']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
