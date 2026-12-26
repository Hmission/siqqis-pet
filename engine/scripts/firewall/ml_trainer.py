# -*- coding: utf-8 -*-
"""攻性防壁 · G15 骨架 · ML 训练流水线（v0.8 · 骨架占位 · 真训练需 3 月样本）
===============================================================

哲学：**在没有足够样本前，永远只产"基线统计"**。
训练脚本骨架已就位，但：
  - 真训练由人工触发（CLI · 非自动化）
  - 产物仍只是"建议信心微调表"，绝不改 action 动词
  - 模型版本手动管理，每次训练写 `data/firewall/ml_training/models/v-<ts>.json`

当前只实现 `--baseline` 子命令：读 `data/firewall/ml_samples/*.jsonl` 全部月
度归档，产 `baseline.json` 统计摘要。让 UI 和 Audit 能看到"已有多少样本"。

CLI：
  python scripts/firewall/ml_trainer.py --baseline
    · 读所有 ml_samples jsonl · 统计样本量 + 信号均值 · 输出 baseline.json
  python scripts/firewall/ml_trainer.py --train --dry-run
    · 若样本 < 90 条 → 拒绝训练并打印 hint
    · 若样本充足 → 当前仍 dry-run（v0.8 骨架 · v1.0 再接真模型）

SOP：docs/sop/OFFENSIVE_FIREWALL_SOP.md §场景 AA
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import statistics
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

SAMPLES_DIR = _ROOT / "data" / "firewall" / "ml_samples"
TRAIN_DIR = _ROOT / "data" / "firewall" / "ml_training"
BASELINE_FILE = TRAIN_DIR / "baseline.json"
HISTORY_FILE = TRAIN_DIR / "history.jsonl"  # v0.9 · G19
MODELS_DIR = TRAIN_DIR / "models"
HISTORY_MAX_LINES = 365  # 保留末一年

MIN_SAMPLES_FOR_TRAIN = 90  # 3 月 × 30 天


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _load_all_samples() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not SAMPLES_DIR.exists():
        return out
    for p in sorted(SAMPLES_DIR.glob("*.jsonl")):
        try:
            for ln in p.read_text(encoding="utf-8-sig").splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except Exception:
                    continue
        except Exception:
            continue
    return out


def _compute_baseline(samples: list[dict[str, Any]]) -> dict[str, Any]:
    """从样本池抽基线统计：样本量 / 信号均值-方差 / 时间跨度 / feedback 累计。"""
    n = len(samples)
    if n == 0:
        return {
            "generated_at": _now_iso(),
            "sample_count": 0,
            "hint": f"no samples yet · run guardian or `python scripts/firewall/immune_sample_collector.py --once`",
            "min_required_for_train": MIN_SAMPLES_FOR_TRAIN,
            "ready_for_train": False,
        }

    # 拿 signals 的各数值字段做 mean/std/min/max
    fields = [
        "drills_engagement_ratio",
        "drills_rounds",
        "drills_engaged",
        "attack_log_total",
        "attack_log_in_window",
        "coverage_on",
        "coverage_total",
        "coverage_avg_on_ratio",
    ]
    stats: dict[str, Any] = {}
    for f in fields:
        vals = []
        for s in samples:
            v = (s.get("signals") or {}).get(f)
            try:
                vals.append(float(v))
            except Exception:
                continue
        if not vals:
            continue
        stats[f] = {
            "mean": round(statistics.fmean(vals), 4),
            "stdev": round(statistics.pstdev(vals), 4) if len(vals) > 1 else 0.0,
            "min": round(min(vals), 4),
            "max": round(max(vals), 4),
            "samples": len(vals),
        }

    # 时间跨度
    ts_list = []
    for s in samples:
        try:
            ts_list.append(_dt.datetime.fromisoformat(str(s.get("ts") or "").replace("Z", "+00:00")))
        except Exception:
            continue
    span_days = 0
    first_ts = last_ts = ""
    if ts_list:
        ts_list.sort()
        first_ts = ts_list[0].isoformat().replace("+00:00", "Z")
        last_ts = ts_list[-1].isoformat().replace("+00:00", "Z")
        span_days = int((ts_list[-1] - ts_list[0]).total_seconds() // 86400)

    return {
        "generated_at": _now_iso(),
        "sample_count": n,
        "span_days": span_days,
        "first_sample_ts": first_ts,
        "last_sample_ts": last_ts,
        "min_required_for_train": MIN_SAMPLES_FOR_TRAIN,
        "ready_for_train": n >= MIN_SAMPLES_FOR_TRAIN,
        "signals_stats": stats,
        "disclaimer": "基线统计 · 非模型 · 永不自动改配置（与 immune_learner 同纲）",
    }


def _write_baseline(payload: dict[str, Any]) -> Path:
    TRAIN_DIR.mkdir(parents=True, exist_ok=True)
    BASELINE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _append_history(payload)
    return BASELINE_FILE


def _append_history(payload: dict[str, Any]) -> None:
    """v0.9 · G19 · 把当次 baseline 的关键摘要挂到 history.jsonl（保末一年 · 单行 JSON）。"""
    try:
        row = {
            "ts": payload.get("generated_at") or _now_iso(),
            "sample_count": int(payload.get("sample_count") or 0),
            "span_days": int(payload.get("span_days") or 0),
            "ready_for_train": bool(payload.get("ready_for_train")),
        }
        sig = payload.get("signals_stats") or {}
        for k in ("drills_engagement_ratio", "attack_log_in_window", "coverage_avg_on_ratio"):
            if k in sig:
                row[f"{k}_mean"] = sig[k].get("mean")
        TRAIN_DIR.mkdir(parents=True, exist_ok=True)
        # 追加
        with HISTORY_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        # 尾截断
        try:
            lines = HISTORY_FILE.read_text(encoding="utf-8-sig").splitlines()
            if len(lines) > HISTORY_MAX_LINES:
                HISTORY_FILE.write_text("\n".join(lines[-HISTORY_MAX_LINES:]) + "\n", encoding="utf-8")
        except Exception:
            pass
    except Exception:
        # history 写入失败不阻塞 baseline 主流程
        pass


def _read_history(limit: int = 60) -> list[dict[str, Any]]:
    """v0.9 · G19 · 读 baseline 历史尾（UI sparkline 消费）。"""
    if not HISTORY_FILE.exists():
        return []
    try:
        lines = HISTORY_FILE.read_text(encoding="utf-8-sig").splitlines()
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for ln in lines[-limit:]:
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            continue
    return out


def _dry_train() -> dict[str, Any]:
    samples = _load_all_samples()
    if len(samples) < MIN_SAMPLES_FOR_TRAIN:
        return {
            "rc": 2,
            "trained": False,
            "reason": f"samples {len(samples)} < required {MIN_SAMPLES_FOR_TRAIN}",
            "hint": "继续积累样本 · guardian 每日 1 条 · 预计 3 月后可训练",
        }
    # 骨架 v0.8 ·真正模型 v1.0 再接 · 此处仅给"未来可训练"信号
    return {
        "rc": 0,
        "trained": False,
        "note": "样本量达标 · 但 v0.8 仍保持 dry-run · 待 v1.0 接真模型",
        "next_step": "人工审阅 baseline.json → 在 v1.0 通过 ADR 批准后切真训练",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", action="store_true", help="产基线统计")
    ap.add_argument("--train", action="store_true", help="尝试训练（骨架·当前仍 dry-run）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--history", type=int, default=0, help="读 baseline 历史尾 N 行（v0.9 · G19）")
    args = ap.parse_args()

    if args.history > 0:
        hist = _read_history(limit=args.history)
        if args.json:
            print(json.dumps({"history": hist}, ensure_ascii=False, indent=2))
        else:
            for r in hist:
                print(
                    f"{r.get('ts','?')}  n={r.get('sample_count',0)}  span={r.get('span_days',0)}d  ready={r.get('ready_for_train')}"
                )
        return 0

    if args.train:
        r = _dry_train()
        print(
            json.dumps(r, ensure_ascii=False, indent=2)
            if args.json
            else f"[ml_trainer.train] rc={r.get('rc')} · trained={r.get('trained')} · {r.get('reason') or r.get('note')}"
        )
        return int(r.get("rc", 0))

    samples = _load_all_samples()
    payload = _compute_baseline(samples)
    if args.dry_run or not args.baseline:
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(
                f"[ml_trainer.baseline] n={payload['sample_count']} · ready={payload['ready_for_train']} · span={payload.get('span_days', 0)}d"
            )
        return 0

    p = _write_baseline(payload)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(
            f"[ml_trainer.baseline] n={payload['sample_count']} · ready={payload['ready_for_train']} → {p.relative_to(_ROOT)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
