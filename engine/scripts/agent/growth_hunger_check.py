#!/usr/bin/env python3
"""growth_hunger_check.py — 成长饥渴信号检测（iter-010 upgrade 产出）

机制：
  - 读 proprioceptive_pulse g 值（通过 gateway 或 direct computation）
  - 读 growth_iteration 最近一次完成时间
  - 若 g < G_THRESHOLD 且距上次完成 > DAYS_THRESHOLD → 写饥渴信号
  - 信号落 data/agent_inbox/growth_hunger.json

用途：
  - guardian_loop.py 每 30 tick 调一次（零 token · 纯 IO）
  - gate perception 读取信号，提示奴家/专工"该开迭代了"
  - 也可手工运行排查: python scripts/agent/growth_hunger_check.py

阈值（可调）：
  G_THRESHOLD = 0.30   # g < 0.30 → 进入饥渴区
  DAYS_THRESHOLD = 3   # 距上次迭代完成 > 3 天

Usage:
  python scripts/agent/growth_hunger_check.py           # 检查 + 写信号
  python scripts/agent/growth_hunger_check.py --dry-run  # 只读不写
  python scripts/agent/growth_hunger_check.py --json     # JSON 输出
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SIGNAL_PATH = ROOT / "data" / "agent_inbox" / "growth_hunger.json"
ITER_DIR = ROOT / "data" / "private" / "nv_yao_inner" / "iterations"
SUBC_PATH = ROOT / ".cursor" / "rules" / "subconscious.mdc"

G_THRESHOLD = 0.30
DAYS_THRESHOLD = 3


def _parse_pulse_g_from_subconscious() -> float | None:
    """从 subconscious.mdc 直接解析 g 值（不依赖网络）。"""
    try:
        text = SUBC_PATH.read_text(encoding="utf-8")
        import re

        m = re.search(
            r"\[v\.([\d.]+)\s+p\.([\d.]+)\s+l\.([\d.]+)\s+c\.([\d.]+)\s+t\.([\d.]+)\s+g\.([\d.]+)\s+s\.([\d.]+)\]",
            text,
        )
        if m:
            return float(m.group(6))
    except Exception:
        pass
    return None


def _last_iter_completed_at() -> str | None:
    """返回最近一次完成迭代的 finished_at 时间字符串。"""
    if not ITER_DIR.exists():
        return None
    latest_finished = None
    for d in sorted(ITER_DIR.iterdir()):
        state_f = d / "state.json"
        if not state_f.exists():
            continue
        try:
            state = json.loads(state_f.read_text(encoding="utf-8"))
            ft = state.get("finished_at", "")
            if ft:
                latest_finished = ft
        except Exception:
            pass
    return latest_finished


def _days_since(finished_at: str) -> float | None:
    """计算从 finished_at 到现在过了多少天。"""
    try:
        ts = datetime.fromisoformat(finished_at.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        return (now - ts).total_seconds() / 86400
    except Exception:
        return None


def check_growth_hunger() -> dict[str, Any]:
    """主检查逻辑。返回结果字典。"""
    result: dict[str, Any] = {
        "ok": True,
        "hunger": False,
        "ts": datetime.now(timezone.utc).isoformat(),
        "g_value": None,
        "days_since_last_iter": None,
        "last_iter_finished_at": None,
        "threshold_g": G_THRESHOLD,
        "threshold_days": DAYS_THRESHOLD,
    }

    g = _parse_pulse_g_from_subconscious()
    result["g_value"] = g

    finished_at = _last_iter_completed_at()
    result["last_iter_finished_at"] = finished_at

    if finished_at:
        days = _days_since(finished_at)
        result["days_since_last_iter"] = round(days, 1) if days else None
    else:
        result["days_since_last_iter"] = None

    if g is not None and g < G_THRESHOLD:
        result["g_low"] = True
    else:
        result["g_low"] = False

    days = result["days_since_last_iter"]
    if days is not None and days > DAYS_THRESHOLD:
        result["days_high"] = True
    else:
        result["days_high"] = False

    if result["g_low"] and result["days_high"]:
        result["hunger"] = True
        result["hunger_reason"] = f"g={g:.2f} < {G_THRESHOLD} 且 距上轮迭代 {days:.1f} 天 > {DAYS_THRESHOLD} 天"
    elif result["g_low"]:
        result["hunger_reason"] = f"g={g:.2f} < {G_THRESHOLD}（但距上次迭代不足阈值）"
    elif result["days_high"]:
        result["hunger_reason"] = f"距上轮迭代 {days:.1f} 天 > {DAYS_THRESHOLD} 天（但 g 尚可）"
    else:
        result["hunger_reason"] = "g 正常且距上次迭代不足阈值"

    return result


def write_signal(signal: dict[str, Any]) -> bool:
    """将饥渴信号写入磁盘。"""
    try:
        SIGNAL_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "_type": "growth_hunger",
            "hunger": signal["hunger"],
            "g_value": signal["g_value"],
            "days_since_last_iter": signal["days_since_last_iter"],
            "last_iter_finished_at": signal["last_iter_finished_at"],
            "hunger_reason": signal.get("hunger_reason", ""),
            "ts": signal["ts"],
        }
        SIGNAL_PATH.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return True
    except OSError:
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="成长饥渴信号检测")
    parser.add_argument("--dry-run", action="store_true", help="只读不写")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    args = parser.parse_args(argv)

    signal = check_growth_hunger()

    if args.json:
        print(json.dumps(signal, ensure_ascii=False, indent=2))
        return 0

    print(f"g 值: {signal['g_value']:.2f}" if signal["g_value"] is not None else "g 值: 无法读取")
    if signal["days_since_last_iter"] is not None:
        print(f"距上次迭代: {signal['days_since_last_iter']} 天")
    else:
        print("距上次迭代: 无记录")

    if signal["hunger"]:
        print(f"\n⚠ 成长饥渴！{signal['hunger_reason']}")
    else:
        print(f"\n✓ 成长正常。{signal['hunger_reason']}")

    if not args.dry_run:
        ok = write_signal(signal)
        if ok:
            print(f"\n→ 信号已写入: {SIGNAL_PATH}")
        else:
            print(f"\n✗ 写入失败")
            return 1
    else:
        print("\n(dry-run，未写信号)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
