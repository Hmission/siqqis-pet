"""攻性防壁 · v1.3 · G29 · 双轨一致性守卡（detector ↔ verdict_v2 drift）

只读脚本 · 永不改任何配置 · 无副作用。

**设计起点**（为何需要）：
  - detector 走 SSOT · verdict_v2 走"多源合判建议"
  - 正常态两者应**同向**：detector=engage 通常 verdict_v2=engaged·detector=quiet 通常 verdict_v2=quiet
  - **异常态**：detector=engage / alert 而 verdict_v2=quiet / watchful —— 说明 catches/serves 三源失灵
    （诱饵未触发 / serve 未注入 / 历史窗口不足）· 需要硅基与大王合议

**核心算法**（纪律第一性）：
  1. 读 history.jsonl 最近 N 条（默认 10）
  2. 每条计算 drift 等级（none / soft / hard）
     - hard：detector=engage 且 verdict_v2=quiet
     - soft：detector=alert 且 verdict_v2 in (quiet, watchful)；或 detector=watch 而 verdict_v2=quiet
  3. 连续 hard drift ≥ 3 → 触发 Guardian 日报高亮 → 提示硅基核查
  4. drift 仅"提示" · **绝不**自动升档 verdict_v2（档位仍由 correlator 硬规则决定 · 三重绝不）

**纪律**：
  - 只读 history.jsonl · 不修改任何 jsonl
  - 不触发任何武器 · 不写 attack_log · 不污染 adversary_fingerprint
  - 产物 `data/firewall/consistency/latest.json` 仅快照 · Guardian 合约只读
  - 若 history.jsonl 为空（冷启动前 4h 无记录）→ 返回 `state=unknown` · 不告警

CLI:
  python -m scripts.firewall.dual_track_consistency
  python -m scripts.firewall.dual_track_consistency --json
  python -m scripts.firewall.dual_track_consistency --window 20
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
_FIREWALL = _ROOT / "data" / "firewall"
_HISTORY = _FIREWALL / "detection_correlation" / "history.jsonl"
_SNAP_DIR = _FIREWALL / "consistency"
_SNAP_FILE = _SNAP_DIR / "latest.json"

# 告警阈值
_HARD_DRIFT_ALERT_N = 3  # 连续 hard drift ≥ 3 → alerted
_WINDOW_DEFAULT = 10  # 默认回看最近 10 条 history

_DET_RANK = {"quiet": 0, "watch": 1, "alert": 2, "engage": 3}
_V2_RANK = {"quiet": 0, "watchful": 1, "alarmed": 2, "engaged": 3}


def _read_jsonl(p: Path) -> list[dict[str, Any]]:
    if not p.exists():
        return []
    out: list[dict[str, Any]] = []
    try:
        with p.open("r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:
                    continue
    except Exception:
        return []
    return out


def _classify_drift(det: str | None, v2: str | None) -> str:
    """单条记录 drift 分级（none/soft/hard）."""
    if not det or not v2:
        return "unknown"
    dr = _DET_RANK.get(str(det).lower())
    vr = _V2_RANK.get(str(v2).lower())
    if dr is None or vr is None:
        return "unknown"
    # detector 高 · verdict_v2 低 → drift
    gap = dr - vr
    if det.lower() == "engage" and v2.lower() == "quiet":
        return "hard"
    if gap >= 2:
        return "hard"
    if gap == 1:
        return "soft"
    return "none"


def evaluate(window: int = _WINDOW_DEFAULT) -> dict[str, Any]:
    """v1.3 · G29 · 读 history 最近 window 条 · 算 drift 汇总 · 判是否 alerted."""
    records = _read_jsonl(_HISTORY)
    tail = records[-window:] if records else []
    per_record: list[dict[str, Any]] = []
    hard_streak_current = 0
    hard_streak_max = 0
    counts = {"none": 0, "soft": 0, "hard": 0, "unknown": 0}
    for rec in tail:
        det = rec.get("detector_verdict")
        v2 = rec.get("verdict_v2")
        drift = _classify_drift(det, v2)
        counts[drift] = counts.get(drift, 0) + 1
        per_record.append(
            {
                "computed_at": rec.get("computed_at"),
                "detector": det,
                "verdict_v2": v2,
                "drift": drift,
            }
        )
        if drift == "hard":
            hard_streak_current += 1
            hard_streak_max = max(hard_streak_max, hard_streak_current)
        else:
            hard_streak_current = 0

    if not tail:
        state = "unknown"
        alerted = False
        note = "history.jsonl 为空或无窗口内记录（可能刚上线 · 等 4h 心跳后再评估）"
    elif hard_streak_current >= _HARD_DRIFT_ALERT_N or hard_streak_max >= _HARD_DRIFT_ALERT_N:
        state = "alerted"
        alerted = True
        note = f"连续 hard drift ≥ {_HARD_DRIFT_ALERT_N}（max={hard_streak_max}）· 三源（catches/serves/detector）疑似失灵 · 请硅基人工核查"
    elif counts.get("hard", 0) >= 1 or counts.get("soft", 0) >= 3:
        state = "watch"
        alerted = False
        note = f"存在 drift（hard={counts.get('hard', 0)} · soft={counts.get('soft', 0)}）· 建议关注 · 暂不告警"
    else:
        state = "ok"
        alerted = False
        note = "两轨一致 · 无显著 drift"

    return {
        "computed_at": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "window": window,
        "records_scanned": len(tail),
        "state": state,
        "alerted": alerted,
        "hard_streak_current": hard_streak_current,
        "hard_streak_max": hard_streak_max,
        "counts": counts,
        "per_record": per_record,
        "note": note,
        "policy_note": "drift 仅提示 · 绝不自动升档 verdict_v2 · 档位由 correlator 硬规则决定 · 三重绝不",
    }


def persist_snapshot(snap: dict[str, Any]) -> Path:
    """v1.3 · G29 · 写快照到 consistency/latest.json（原子替换 · 永不改旧 jsonl）."""
    _SNAP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _SNAP_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(_SNAP_FILE)
    return _SNAP_FILE


def snapshot() -> dict[str, Any]:
    """UI / Guardian 只读接口 · 若 latest.json 存在则读 · 否则现算."""
    if _SNAP_FILE.exists():
        try:
            return json.loads(_SNAP_FILE.read_text(encoding="utf-8-sig"))
        except Exception:
            pass
    return evaluate(window=_WINDOW_DEFAULT)


def _cli() -> int:
    ap = argparse.ArgumentParser(description="v1.3 · G29 · detector ↔ verdict_v2 双轨一致性守卡（只读）")
    ap.add_argument("--window", type=int, default=_WINDOW_DEFAULT, help="回看最近 N 条 history（默认 10）")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    ap.add_argument("--persist", action="store_true", help="把快照写到 consistency/latest.json（Guardian 日步用）")
    args = ap.parse_args()

    snap = evaluate(window=max(1, args.window))
    if args.persist:
        out = persist_snapshot(snap)
        snap["snapshot_path"] = str(out)

    if args.json:
        print(json.dumps(snap, ensure_ascii=False, indent=2))
        return 0

    print(f"[dual_track_consistency] state={snap['state']} alerted={snap['alerted']}")
    print(f"  window={snap['window']} records_scanned={snap['records_scanned']}")
    print(f"  counts={snap['counts']} hard_streak_max={snap['hard_streak_max']}")
    print(f"  note: {snap['note']}")
    return 0


if __name__ == "__main__":
    sys.exit(_cli())
