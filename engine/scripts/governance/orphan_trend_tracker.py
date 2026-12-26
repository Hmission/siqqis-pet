"""orphan_anchors 趋势追踪与回归告警（v2.0 P3）。

每次 manifest 重建后自动记录 orphan_anchors 时间序列数据点。
提供回归检测函数供 cognitive_map 和 governance health check 消费。

SSOT: docs/platform/6D_AUDIT_REPAIR_PLAN_20260609.md §7.4 Phase 3
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

__all__ = [
    "record_trend_point",
    "check_regression",
    "get_trend_history",
    "TREND_FILE",
]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TREND_FILE = PROJECT_ROOT / "data" / "governance" / "orphan_trend.jsonl"
MANIFEST_PATH = PROJECT_ROOT / "data" / "code_facts_manifest.json"


def _read_manifest_orphan_count(manifest_path: Path) -> Optional[int]:
    """从 manifest 读取 orphan_anchors 计数。"""
    if not manifest_path.exists():
        return None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        counts = data.get("counts", {})
        val = counts.get("orphan_anchors")
        return val if isinstance(val, int) else None
    except (json.JSONDecodeError, OSError):
        return None


def record_trend_point(
    manifest_path: Path = MANIFEST_PATH,
    trend_file: Path = TREND_FILE,
) -> Optional[dict]:
    """从 manifest 读取当前 orphan_anchors 并追加一条趋势记录。

    返回写入的数据点 dict，manifest 不可读时返回 None。
    """
    count = _read_manifest_orphan_count(manifest_path)
    if count is None:
        return None

    point = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "orphan_anchors": count,
    }

    trend_file.parent.mkdir(parents=True, exist_ok=True)
    with trend_file.open("a", encoding="utf-8") as f:
        f.write(json.dumps(point, ensure_ascii=False) + "\n")

    return point


def get_trend_history(
    trend_file: Path = TREND_FILE,
) -> list[dict]:
    """读取全部趋势历史，返回按时间排序的数据点列表。"""
    if not trend_file.exists():
        return []
    points = []
    for line in trend_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            points.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return points


def check_regression(
    manifest_path: Path = MANIFEST_PATH,
    trend_file: Path = TREND_FILE,
    threshold_pct: float = 10.0,
) -> dict:
    """检测 orphan_anchors 是否相对历史最低值发生回归。

    返回 dict:
      - regressed: bool — 是否超过阈值
      - current: int — 当前 orphan_anchors
      - historical_min: int — 历史最低值
      - delta: int — 相对最低值的增量
      - delta_pct: float — 相对最低值的百分比增量
      - message: str — 人类可读的告警/正常消息
    """
    current = _read_manifest_orphan_count(manifest_path)
    history = get_trend_history(trend_file)

    if current is None:
        return {
            "regressed": False,
            "current": None,
            "historical_min": None,
            "delta": None,
            "delta_pct": None,
            "message": "manifest 不可读，跳过回归检测",
        }

    if not history:
        return {
            "regressed": False,
            "current": current,
            "historical_min": current,
            "delta": 0,
            "delta_pct": 0.0,
            "message": f"首次记录 orphan_anchors={current}，无历史对比基准",
        }

    historical_min = min(p.get("orphan_anchors", float("inf")) for p in history)
    if historical_min == float("inf"):
        historical_min = current

    delta = current - historical_min
    delta_pct = (delta / historical_min * 100) if historical_min > 0 else 0.0
    regressed = delta_pct > threshold_pct

    if regressed:
        msg = (
            f"[ORPHAN REGRESSION] orphan_anchors={current} 相对历史最低值 "
            f"{historical_min} 上升了 {delta} 项 ({delta_pct:.1f}%)，"
            f"超过阈值 {threshold_pct}%。请检查近期代码变更是否引入了新孤儿符号。"
        )
    else:
        msg = (
            f"orphan_anchors={current} 正常 "
            f"(历史最低={historical_min}, delta={delta:+d})"
        )

    return {
        "regressed": regressed,
        "current": current,
        "historical_min": historical_min,
        "delta": delta,
        "delta_pct": round(delta_pct, 2),
        "message": msg,
    }
