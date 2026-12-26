# -*- coding: utf-8 -*-
"""攻性防壁 · 免疫学习骨架（v0.6 · G9）
===============================================================

哲学：**只给建议 · 不自动改配置。**合规兜底——人工确认是最后一道闸。

Dataflow（只读）:
  - drills 近 5 份：data/firewall/drills/drill-*.jsonl + 对应 report-*.md
  - attack_log 24h：data/firewall/attack_log.jsonl
  - stage_coverage 当前：_arsenal_state() + stage_mapping.yaml
  - （可选）stage_coverage_history 末 30 天

输出:
  data/firewall/immune_suggestions/YYYY-MM-DDTHHMM.json  （时间戳）
  data/firewall/immune_suggestions/latest.json            （最新快照·拷贝）

建议结构:
  {
    "generated_at": "ISO",
    "source_window_hours": 24,
    "count": 3,
    "signals": { drills_engagement, attack_log_total, coverage_avg_on, ... },
    "suggestions": [
      {
        "weapon": "prompt_bomb",
        "action": "raise_alertness",        # 建议动词 · 非命令
        "reason_cn": "...",
        "evidence": { drills_engaged: 0, window: 5 },
        "confidence": 0.6,
        "stage": "pollute"
      },
      ...
    ],
    "disclaimer": "人工复核后再由管理员手动开关"
  }

CLI:
  python scripts/firewall/immune_learner.py --once
    - 单次跑 · 产物写 data/firewall/immune_suggestions/
  python scripts/firewall/immune_learner.py --dry-run
    - 只打印 · 不落盘
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from siqqis_core.firewall.events import read_jsonl_tail

IMMUNE_DIR = _ROOT / "data" / "firewall" / "immune_suggestions"
LATEST_FILE = IMMUNE_DIR / "latest.json"
FEEDBACK_FILE = _ROOT / "data" / "firewall" / "immune_feedback.jsonl"


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def read_drills_recent(root: Path, limit: int = 5) -> dict[str, Any]:
    directory = root / "data" / "firewall" / "drills"
    if not directory.exists():
        return {"status": "unknown", "reason": "file_missing", "drills": []}
    files = sorted(directory.glob("drill-*.jsonl"), reverse=True)[:limit]
    drills: list[dict[str, Any]] = []
    malformed = 0
    for path in files:
        sampled = read_jsonl_tail(path)
        if sampled["status"] != "ok":
            return {**sampled, "drills": drills}
        malformed += int(sampled.get("malformed_lines") or 0)
        rows = sampled["events"]
        drills.append(
            {
                "source": path.name,
                "rounds": len(rows),
                "engaged": sum(1 for row in rows if int(row.get("status") or -1) >= 0),
                "transport_errors": sum(1 for row in rows if int(row.get("status") or -1) < 0 or row.get("error")),
            }
        )
    return {
        "status": "partial" if malformed else "ok",
        "reason": "malformed_lines" if malformed else None,
        "malformed_lines": malformed,
        "drills": drills,
    }


def _derive_signals(
    situation: dict[str, Any], drills_read: dict[str, Any], history_read: dict[str, Any]
) -> tuple[dict[str, Any], list, dict, dict]:
    drills = drills_read.get("drills") or []
    arsenal = situation.get("arsenal") or {}
    capabilities = situation.get("capabilities") or {}
    attack = situation.get("stranger_attempts") or {}
    total_engaged = sum(int(drill.get("engaged") or 0) for drill in drills)
    total_rounds = sum(int(drill.get("rounds") or 0) for drill in drills)
    eng_ratio = (total_engaged / total_rounds) if total_rounds else 0.0
    total = len(capabilities)
    total_on = sum(1 for capability in capabilities.values() if capability.get("effective_enabled") is True)
    avg_on = (total_on / total) if total else 0.0
    return (
        {
            "drills_samples": len(drills),
            "drills_engaged": total_engaged,
            "drills_rounds": total_rounds,
            "drills_engagement_ratio": round(eng_ratio, 3),
            "drills_transport_errors": sum(int(drill.get("transport_errors") or 0) for drill in drills),
            "drills_data_quality": drills_read["status"],
            "attack_log_total": attack.get("honey_triggered"),
            "attack_log_in_window": attack.get("honey_triggered_24h"),
            "attack_log_data_quality": attack.get("data_quality") or "unknown",
            "coverage_on": total_on,
            "coverage_total": total,
            "coverage_avg_on_ratio": round(avg_on, 3),
            "coverage_data_quality": arsenal.get("data_quality") or "unknown",
            "history_points": len(history_read.get("events") or []),
            "history_data_quality": history_read["status"],
        },
        drills,
        arsenal,
        {"total_on": total_on, "total_weapons": total},
    )


def _generate_suggestions(
    signals: dict[str, Any], drills: list, arsenal: dict, stage_cov: dict
) -> list[dict[str, Any]]:
    """轻量启发式规则 · 输出非强制建议。未来接 ML 模型由此处长成。"""
    out: list[dict[str, Any]] = []

    # R1 · 演练参与率过低 → 建议提高 detector 灵敏度（触发率低 = 盾厚或盾迟钝）
    if (
        signals["drills_data_quality"] == "ok"
        and signals["drills_transport_errors"] == 0
        and signals["drills_rounds"] > 0
        and signals["drills_engagement_ratio"] < 0.3
    ):
        out.append(
            {
                "weapon": "detector",
                "action": "raise_alertness",
                "reason_cn": "红队演练触发率 < 30% · 盾可能迟钝或演练场景太温和 · 建议审阅 detector 阈值或升级场景",
                "evidence": {
                    "engagement_ratio": signals["drills_engagement_ratio"],
                    "rounds": signals["drills_rounds"],
                    "samples": signals["drills_samples"],
                },
                "confidence": 0.55,
                "stage": "detect",
            }
        )

    # R2 · 24h attack_log 激增 → 建议检查 honey / banner 污染强度
    if signals["attack_log_in_window"] > 200:
        out.append(
            {
                "weapon": "honey_trap",
                "action": "review_dwell_time",
                "reason_cn": "24h attack_log > 200 条 · 建议复核 honey_trap 延迟值与 banner 欺骗强度 · 防止诱饵饱和失效",
                "evidence": {"in_window": signals["attack_log_in_window"]},
                "confidence": 0.6,
                "stage": "pollute",
            }
        )

    # R3 · stage 覆盖率 < 40% → 建议补足
    if signals["coverage_total"] > 0 and signals["coverage_avg_on_ratio"] < 0.4:
        out.append(
            {
                "weapon": "arsenal",
                "action": "raise_coverage",
                "reason_cn": f"全盾平均启用率 {int(signals['coverage_avg_on_ratio']*100)}% (<40%) · 建议审阅未开武器并评估影响面",
                "evidence": {
                    "on": signals["coverage_on"],
                    "total": signals["coverage_total"],
                },
                "confidence": 0.5,
                "stage": "immortalize",
            }
        )

    # R4 · 长期没跑演练（drills_samples == 0） → 建议启用 drill_schedule
    if signals["drills_data_quality"] == "ok" and signals["drills_samples"] == 0:
        out.append(
            {
                "weapon": "red_team_drill",
                "action": "enable_schedule",
                "reason_cn": "最近 5 次样本窗口内未见任何演练样本 · 建议在 config/firewall/drill_schedule.yaml 开 enabled:true",
                "evidence": {"samples": 0},
                "confidence": 0.8,
                "stage": "self_upgrade",
            }
        )

    # R5 · detector 灵敏但 attack_log 近乎空 → 盾可能过于保守
    if (
        signals["drills_data_quality"] == "ok"
        and signals["drills_transport_errors"] == 0
        and signals["attack_log_data_quality"] == "ok"
        and signals["drills_engagement_ratio"] > 0.8
        and signals["attack_log_in_window"] < 5
    ):
        out.append(
            {
                "weapon": "detector",
                "action": "review_threshold",
                "reason_cn": "演练 80%+ 触发但 24h 实际 attack_log < 5 条 · 盾可能过于保守 · 建议复核误报率",
                "evidence": {
                    "engagement_ratio": signals["drills_engagement_ratio"],
                    "log_in_window": signals["attack_log_in_window"],
                },
                "confidence": 0.5,
                "stage": "self_upgrade",
            }
        )
    return out


def _read_feedback_stats() -> dict[str, dict[str, int]]:
    """v0.7 · G13 · 读反馈 jsonl 累加 accept/reject/deferred/note 计数（按 weapon::action）."""
    out: dict[str, dict[str, int]] = {}
    if not FEEDBACK_FILE.exists():
        return out
    try:
        lines = FEEDBACK_FILE.read_text(encoding="utf-8-sig").splitlines()
    except Exception:
        return out
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except Exception:
            continue
        key = f"{r.get('weapon')}::{r.get('action')}"
        bucket = out.setdefault(key, {"accept": 0, "reject": 0, "deferred": 0, "note": 0})
        d = r.get("decision") or ""
        if d in bucket:
            bucket[d] += 1
    return out


def _read_recent_decision_timestamps(weapon: str, action: str, decision: str, cutoff_days: int = 14) -> list[str]:
    """v0.8/v0.9 · 拉取最近 `cutoff_days` 内对 (weapon, action) 的指定 decision 时戳序列。"""
    if not FEEDBACK_FILE.exists():
        return []
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=cutoff_days)
    out: list[str] = []
    try:
        lines = FEEDBACK_FILE.read_text(encoding="utf-8-sig").splitlines()
    except Exception:
        return []
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except Exception:
            continue
        if (r.get("weapon") or "") != weapon or (r.get("action") or "") != action:
            continue
        if (r.get("decision") or "") != decision:
            continue
        ts = str(r.get("ts") or "")
        try:
            t = _dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except Exception:
            continue
        if t >= cutoff:
            out.append(ts)
    return out


def _read_recent_reject_timestamps(weapon: str, action: str, cutoff_days: int = 14) -> list[str]:
    """v0.8 · G16 · 兼容别名 · 等价 `_read_recent_decision_timestamps(..., 'reject', ...)`."""
    return _read_recent_decision_timestamps(weapon, action, "reject", cutoff_days)


def _derive_cooldown(weapon: str, action: str, reject_threshold: int = 5, cooldown_days: int = 7) -> dict[str, Any]:
    """v0.8 · G16 · 若最近 14 天内 reject ≥ 阈值 → 进入冷冻期。
    v0.9 · G18 · accept 快速解冻：若窗内又有 accept × N（N≥1）·
      `effective_cooldown_days = max(1, cooldown_days / (1 + N_late_accept))`
      其中 `N_late_accept` = 最后一次 reject **之后**的 accept 条数。

    冷冻期内 confidence 钉封底；冷冻期外恢复正常调分。
    """
    rejects = _read_recent_reject_timestamps(weapon, action, cutoff_days=14)
    if len(rejects) < reject_threshold:
        return {"frozen": False, "reject_14d": len(rejects), "threshold": reject_threshold}
    rejects_sorted = sorted(rejects)
    last_reject = rejects_sorted[-1]
    try:
        last_t = _dt.datetime.fromisoformat(last_reject.replace("Z", "+00:00"))
    except Exception:
        last_t = _dt.datetime.now(_dt.timezone.utc)

    # v0.9 · G18 · 数末次 reject 之后的 accept 数
    late_accepts: list[str] = []
    for ts in _read_recent_decision_timestamps(weapon, action, "accept", cutoff_days=14):
        try:
            t = _dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except Exception:
            continue
        if t > last_t:
            late_accepts.append(ts)
    n_thaw = len(late_accepts)
    effective_cooldown_days = max(1.0, float(cooldown_days) / float(1 + n_thaw))
    frozen_until = last_t + _dt.timedelta(days=effective_cooldown_days)
    now = _dt.datetime.now(_dt.timezone.utc)
    thaw_meta = {
        "late_accepts": n_thaw,
        "effective_cooldown_days": round(effective_cooldown_days, 2),
        "base_cooldown_days": cooldown_days,
    }
    if frozen_until <= now:
        return {
            "frozen": False,
            "reject_14d": len(rejects),
            "threshold": reject_threshold,
            "expired_at": frozen_until.isoformat().replace("+00:00", "Z"),
            **thaw_meta,
        }
    remaining_sec = int((frozen_until - now).total_seconds())
    return {
        "frozen": True,
        "reject_14d": len(rejects),
        "threshold": reject_threshold,
        "cooldown_days": cooldown_days,
        "last_reject": last_reject,
        "frozen_until": frozen_until.isoformat().replace("+00:00", "Z"),
        "remaining_sec": remaining_sec,
        **thaw_meta,
    }


def _apply_feedback_confidence(
    suggestions: list[dict[str, Any]], fb_stats: dict[str, dict[str, int]]
) -> list[dict[str, Any]]:
    """v0.7 · G13 · 依据历史反馈调 confidence · reject 多则降 · accept 多则加 · 永不改 action 本身。
    v0.8 · G16 · 再叠一层冷冻期：若近 14 天内 reject ≥ 5 · frozen_until = last_reject + 7 天 · confidence 钉封底。
    """
    out = []
    for s in suggestions:
        weapon = s.get("weapon") or ""
        action = s.get("action") or ""
        key = f"{weapon}::{action}"
        fb = fb_stats.get(key)
        conf = float(s.get("confidence", 0.5))
        delta = 0.0
        feedback_meta: dict[str, Any] = {"found": False}
        if fb:
            rej = fb.get("reject", 0)
            acc = fb.get("accept", 0)
            dfd = fb.get("deferred", 0)
            # 降分：每个 reject −0.15 · 封底 0.05
            # 加分：每个 accept +0.05 · 封顶 0.95
            # deferred 不调 · 仅记账
            delta = min(0.3, 0.05 * acc) - min(0.45, 0.15 * rej)
            feedback_meta = {
                "found": True,
                "accept": acc,
                "reject": rej,
                "deferred": dfd,
                "delta": round(delta, 3),
            }
        new_conf = max(0.05, min(0.95, conf + delta))

        cooldown = _derive_cooldown(weapon, action)
        if cooldown.get("frozen"):
            new_conf = 0.05
            feedback_meta["frozen"] = True
            feedback_meta["frozen_until"] = cooldown.get("frozen_until")
            feedback_meta["remaining_sec"] = cooldown.get("remaining_sec")
        else:
            feedback_meta["frozen"] = False
        # v0.9 · G18 · 加速解冻证据 · UI 透出 ☼ badge
        if "late_accepts" in cooldown:
            feedback_meta["late_accepts"] = cooldown.get("late_accepts")
        if "effective_cooldown_days" in cooldown:
            feedback_meta["effective_cooldown_days"] = cooldown.get("effective_cooldown_days")

        s_new = dict(s)
        s_new["confidence_raw"] = round(conf, 3)
        s_new["confidence"] = round(new_conf, 3)
        s_new["feedback"] = feedback_meta
        s_new["cooldown"] = cooldown
        out.append(s_new)
    return out


def _build_payload() -> dict[str, Any]:
    from siqqis_core.api.firewall_router import build_situation

    situation = build_situation(_ROOT)
    drills_read = read_drills_recent(_ROOT)
    history_read = read_jsonl_tail(_ROOT / "data" / "firewall" / "stage_coverage_history.jsonl", max_lines=30)
    signals, drills, arsenal, stage_cov = _derive_signals(situation, drills_read, history_read)
    source_status = {
        "arsenal": signals["coverage_data_quality"],
        "attack_log": signals["attack_log_data_quality"],
        "drills": signals["drills_data_quality"],
        "history": signals["history_data_quality"],
    }
    blocked = any(source_status[name] != "ok" for name in ("arsenal", "attack_log", "drills"))
    feedback_stats = {} if blocked else _read_feedback_stats()
    suggestions = [] if blocked else _generate_suggestions(signals, drills, arsenal, stage_cov)
    if not blocked:
        suggestions = _apply_feedback_confidence(suggestions, feedback_stats)
    return {
        "generated_at": _now_iso(),
        "status": "blocked" if blocked else "ok",
        "reason": "source_unavailable" if blocked else None,
        "source_window_hours": 24,
        "count": None if blocked else len(suggestions),
        "signals": signals,
        "suggestions": suggestions,
        "source_status": source_status,
        "feedback_stats": feedback_stats,
        "disclaimer": "人工复核后再由管理员手动开关（不自动改配置）",
        "ssot_docs": [
            "docs/platform/SIQQIS_OFFENSIVE_FIREWALL_DESIGN.md §阶段 5",
            "docs/sop/OFFENSIVE_FIREWALL_SOP.md §场景 T",
            "docs/sop/OFFENSIVE_FIREWALL_SOP.md §场景 U",
        ],
    }


def _write_snapshots(payload: dict[str, Any]) -> Path:
    IMMUNE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H%M")
    p = IMMUNE_DIR / f"{stamp}.json"
    data = json.dumps(payload, ensure_ascii=False, indent=2)
    p.write_text(data, encoding="utf-8")
    LATEST_FILE.write_text(data, encoding="utf-8")
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="只跑一次 · 落盘")
    ap.add_argument("--dry-run", action="store_true", help="只打印 · 不落盘")
    ap.add_argument("--json", action="store_true", help="打印 JSON · 隐藏人读摘要")
    args = ap.parse_args()

    payload = _build_payload()
    if args.dry_run:
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"[immune_learner] dry-run · {payload['count']} 条建议")
            for s in payload["suggestions"]:
                print(f"  · [{s['stage']}] {s['weapon']} → {s['action']} · conf={s['confidence']}")
        return 0

    p = _write_snapshots(payload)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"[immune_learner] {payload['count']} 条建议 → {p.relative_to(_ROOT)}")
        print(f"  latest · {LATEST_FILE.relative_to(_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
