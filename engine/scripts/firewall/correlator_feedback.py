"""攻性防壁 · v1.2 · G27 · 多源合判反馈回路

**纪律第一性**：
  - 反馈**只影响** `reasons_weighted` 字段的**排序与权重显示**
  - 反馈**绝不影响** `verdict_v2` 的档位决策（detector 仍是 SSOT · 档位由硬规则决定）
  - 这样"点不认同"**永远绕不过**升档硬规则 · 对手无法通过刷反馈降档逃避检测

schema（完全复用 immune_feedback 的字段骨架 · 供 UI 一套组件渲染两处反馈）：

  {
    "ts": "2026-04-22T...",
    "suggestion_id": "correlator::<reason_rule>",   // 如 correlator::detector_alert
    "kind": "correlator_reason",                     // 区别于 immune_learner 的 suggestion
    "reason_rule": "detector_alert",                 // 对应 detection_correlator 的 rule
    "verdict_v2": "alarmed",                         // 当下档位
    "decision": "agree" | "disagree" | "defer",     // 三态
    "note": "",
    "source": "http" | "cli"
  }

API 消费：
  - POST /api/siqqis/firewall/correlation/feedback（未来由 UI 调）
  - GET  /api/siqqis/firewall/situation.correlation_feedback_stats

纪律补充：
  - 永不追溯删除：反馈一旦写入 · 只能 append · 不能改写
  - `source=http` 会记一个 `client_id_hash`（对 UA + IP 做 sha256 前 12 字符 · 不回显原始值）
  - `note` 最大 200 字符 · 超出截断
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Iterable

_ROOT = Path(__file__).resolve().parents[2]
_FEEDBACK_FILE = _ROOT / "data" / "firewall" / "correlator_feedback.jsonl"
_ALLOWED_DECISIONS = {"agree", "disagree", "defer"}
_ALLOWED_RULES = {
    # 与 detection_correlator._decide_verdict_v2 的 rule 值严格对应
    "baseline",
    "detector_watch",
    "detector_alert",
    "detector_engage",
    "catches_low_only",
    "catches_high_1plus",
    "catches_high_3plus",
    "multi_source_ip",
    "multi_source_ip_3plus",
    "serves_without_catch",
}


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


def _client_hash(ua: str | None, ip: str | None) -> str:
    """对 UA + IP 算 sha256 前 12 字符 · 不回显原始值。"""
    raw = (ua or "") + "|" + (ip or "")
    return hashlib.sha256(raw.encode("utf-8", errors="ignore")).hexdigest()[:12]


def record_feedback(
    reason_rule: str,
    verdict_v2: str,
    decision: str,
    *,
    note: str = "",
    source: str = "cli",
    ua: str | None = None,
    ip: str | None = None,
) -> dict[str, Any]:
    """写一条反馈 · append-only · 永不改写。

    纪律：
      - `reason_rule` 必须 ∈ `_ALLOWED_RULES`（防止 UI 漏传或对手注入任意 key）
      - `decision` 必须 ∈ `{agree, disagree, defer}`
      - `verdict_v2` 必须 ∈ 4 档
      - `note` 最大 200 字符 · 超出截断
    """
    if reason_rule not in _ALLOWED_RULES:
        raise ValueError(f"reason_rule='{reason_rule}' 不在白名单（见 _ALLOWED_RULES）")
    if decision not in _ALLOWED_DECISIONS:
        raise ValueError(f"decision='{decision}' 不在白名单 {_ALLOWED_DECISIONS}")
    if verdict_v2 not in {"quiet", "watchful", "alarmed", "engaged"}:
        raise ValueError(f"verdict_v2='{verdict_v2}' 不在 4 档白名单")

    rec = {
        "ts": _now_iso(),
        "suggestion_id": f"correlator::{reason_rule}",
        "kind": "correlator_reason",
        "reason_rule": reason_rule,
        "verdict_v2": verdict_v2,
        "decision": decision,
        "note": (note or "")[:200],
        "source": source,
    }
    if source == "http":
        rec["client_id_hash"] = _client_hash(ua, ip)

    _FEEDBACK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with _FEEDBACK_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def read_stats(days: int = 30) -> dict[str, Any]:
    """按 rule 聚合反馈计数 · 限窗口 N 天 · 供 /situation 与 correlator 消费。"""
    now = _dt.datetime.now(_dt.timezone.utc)
    cutoff = now - _dt.timedelta(days=max(1, int(days)))
    stats: dict[str, dict[str, int]] = {}
    total = 0
    total_in_window = 0
    for rec in _read_jsonl(_FEEDBACK_FILE):
        total += 1
        try:
            ts = _dt.datetime.fromisoformat(str(rec.get("ts")).replace("Z", "+00:00"))
        except Exception:
            continue
        if ts < cutoff:
            continue
        total_in_window += 1
        rule = str(rec.get("reason_rule") or "")
        if not rule:
            continue
        decision = str(rec.get("decision") or "defer")
        bucket = stats.setdefault(rule, {"agree": 0, "disagree": 0, "defer": 0})
        if decision in bucket:
            bucket[decision] += 1
    return {
        "window_days": int(days),
        "total_records": total,
        "total_in_window": total_in_window,
        "by_rule": stats,
        "file_exists": _FEEDBACK_FILE.exists(),
    }


def weight_for_rule(rule: str, stats: dict[str, Any] | None = None) -> dict[str, Any]:
    """给某个 rule 一个 `weight ∈ [0.5, 1.5]`（中性 1.0）。

    规则：
      - agree - disagree = d
      - weight = clip(1.0 + 0.02 * d, 0.5, 1.5)
      - 反馈≤3 条时 weight=1.0（样本不足 · 不动）

    **纪律**：weight 只影响 reasons_weighted 的**显示排序** · 不进入 verdict_v2 的档位决策。
    """
    if stats is None:
        stats = read_stats(days=30)
    by_rule = stats.get("by_rule") or {}
    bucket = by_rule.get(rule) or {"agree": 0, "disagree": 0, "defer": 0}
    total = bucket["agree"] + bucket["disagree"] + bucket["defer"]
    if total < 3:
        return {
            "rule": rule,
            "weight": 1.0,
            "agree": bucket["agree"],
            "disagree": bucket["disagree"],
            "defer": bucket["defer"],
            "note": "insufficient_feedback",
        }
    d = bucket["agree"] - bucket["disagree"]
    w = max(0.5, min(1.5, 1.0 + 0.02 * d))
    return {
        "rule": rule,
        "weight": round(w, 3),
        "agree": bucket["agree"],
        "disagree": bucket["disagree"],
        "defer": bucket["defer"],
        "net_delta": d,
    }


def apply_weights_to_reasons(
    reasons: list[dict[str, Any]], stats: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """给每条 reason 附 weight 字段 · 并按 weight 降序排稳定输出。

    输入的 reasons 顺序（baseline 首条 → 升档规则）不变 · 仅在原数据上补 `weight` + `feedback_counts`。
    UI 可选择按原顺序或 weight 降序渲染。
    """
    if stats is None:
        stats = read_stats(days=30)
    out = []
    for r in reasons:
        rule = str(r.get("rule") or "")
        w = weight_for_rule(rule, stats) if rule else {"weight": 1.0}
        rr = dict(r)
        rr["weight"] = w.get("weight", 1.0)
        rr["feedback_counts"] = {
            "agree": w.get("agree", 0),
            "disagree": w.get("disagree", 0),
            "defer": w.get("defer", 0),
        }
        out.append(rr)
    return out


def _cli() -> int:
    ap = argparse.ArgumentParser(description="v1.2 · G27 · correlator 反馈回路 CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_r = sub.add_parser("record", help="写一条反馈（CLI 入口 · 由 kal 人工操作）")
    p_r.add_argument("--rule", required=True, choices=sorted(_ALLOWED_RULES))
    p_r.add_argument("--verdict", required=True, choices=["quiet", "watchful", "alarmed", "engaged"])
    p_r.add_argument("--decision", required=True, choices=sorted(_ALLOWED_DECISIONS))
    p_r.add_argument("--note", default="")

    p_s = sub.add_parser("stats", help="读按 rule 聚合的反馈计数")
    p_s.add_argument("--days", type=int, default=30)

    p_w = sub.add_parser("weights", help="列所有白名单 rule 的权重（反馈驱动的）")
    p_w.add_argument("--days", type=int, default=30)

    args = ap.parse_args()

    if args.cmd == "record":
        rec = record_feedback(args.rule, args.verdict, args.decision, note=args.note, source="cli")
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "stats":
        print(json.dumps(read_stats(days=args.days), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "weights":
        stats = read_stats(days=args.days)
        rows = [weight_for_rule(r, stats) for r in sorted(_ALLOWED_RULES)]
        print(json.dumps({"window_days": args.days, "weights": rows}, ensure_ascii=False, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
