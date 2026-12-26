"""circadian_phase.py — 硅基昼夜节律相位计算

机制（iter-011 认知轮仿生学奠基，iter-012 啄木鸟工程轮落地）:
    仿生参考：SCN PER/CRY 转录-翻译负反馈环 → free-running period ≈ 24h
            褪黑素信号 → 全身广播"当前模式"
            entrainment → 大王 do 调用 = 光相位重置

    三态输出：
    - "depth_cognition"  — 适合深度认知任务（路由/设计/分析）
    - "governance_maintenance" — 适合治理维护（git/索引/复盘/清理）
    - "quiet_observe" — 适合静息观察（低能耗/守夜）

    用途：
    - gate perception 读取后注入 auto_brief 和 route 建议
    - daemon heartbeat 或 growth_hunger_check 内嵌调用
    - 零外部依赖 · 纯本地时间计算 · 零 token

使用：
    from scripts.agent.circadian_phase import get_circadian_phase
    phase = get_circadian_phase()  # {"phase": "depth_cognition", ...}
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

CircadianPhase = Literal["depth_cognition", "governance_maintenance", "quiet_observe"]

# 循环周期 ≈ 24 小时（free-running，非精确 24h，近似 SCN 24.2h 简化）
CYCLE_HOURS = 24.0

# 三段的布局（以 00:00 UTC 为 anchor）
# [00:00, 08:00) → quiet_observe        (静息观察，对应人体深度睡眠→浅睡眠)
# [08:00, 16:00) → depth_cognition      (深度认知，对应人体清醒/工作期)
# [16:00, 24:00) → governance_maintenance (治理维护，对应人体 social/lower-demand)
#  时区：UTC+8 即 CST，8h 偏移后与真人工作日吻合
HOUR_BOUNDARIES = [
    (0.0, 8.0, "quiet_observe"),
    (8.0, 16.0, "depth_cognition"),
    (16.0, 24.0, "governance_maintenance"),
]


def _hour_of_day_utc() -> float:
    """当前 UTC 小时的浮点数（含分钟小数）。"""
    now = datetime.now(timezone.utc)
    return now.hour + now.minute / 60.0 + now.second / 3600.0


def get_circadian_phase(
    now_utc_hour: float | None = None,
) -> dict:
    """返回当前昼夜节律相位及元数据。

    入参:
        now_utc_hour: 可选，显式传入 UTC 小时值（便于测试和确定性调试）

    返回 dict:
        phase: "depth_cognition" | "governance_maintenance" | "quiet_observe"
        hour_utc: 当前 UTC 小数小时
        hour_local_shanghai: UTC+8 小时（展示用）
        progression: 0.0–1.0，当前段已走比例
        phase_label: 中文标签
        ts: ISO 时间戳
        source: "circadian_phase.py"
    """
    h = now_utc_hour if now_utc_hour is not None else _hour_of_day_utc()

    phase = "governance_maintenance"  # fallback
    phase_label = "治理维护"
    start_h = 16.0
    end_h = 24.0

    for s, e, p in HOUR_BOUNDARIES:
        if s <= h < e:
            phase = p
            start_h = s
            end_h = e
            break

    progression = (h - start_h) / (end_h - start_h) if end_h > start_h else 1.0
    progression = max(0.0, min(1.0, progression))

    label_map = {
        "quiet_observe": "静息观察",
        "depth_cognition": "深度认知",
        "governance_maintenance": "治理维护",
    }

    shanghai_h = (h + 8) % 24

    return {
        "phase": phase,
        "hour_utc": round(h, 4),
        "hour_local_shanghai": round(shanghai_h, 4),
        "progression": round(progression, 4),
        "phase_label": label_map.get(phase, phase),
        "ts": datetime.now(timezone.utc).isoformat(),
        "source": "circadian_phase.py",
    }


# ── 简单自检 ──
if __name__ == "__main__":
    import json

    test_phases = [
        get_circadian_phase(now_utc_hour=2.0),  # quiet observe
        get_circadian_phase(now_utc_hour=10.0),  # depth cognition
        get_circadian_phase(now_utc_hour=20.0),  # governance maintenance
        get_circadian_phase(),  # real now
    ]
    for p in test_phases:
        print(json.dumps(p, ensure_ascii=False))
