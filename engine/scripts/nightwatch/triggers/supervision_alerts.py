# -*- D-SELF-DESC -*-
# module: scripts.nightwatch.triggers.supervision_alerts
# purpose: T1 触发源 · 獬豸督查告警近期高严重度条目监测
# modify_preconditions:
#   - 读 docs/platform/SIQQIS_NIGHTWATCH_WAVE_B_DESIGN.md §5 T1 契约
#   - 读 scripts/governance/governance_health_check.py::check_supervision_alerts_stream
#     了解 jsonl 结构（ts/severity/dimension/title/evidence_ref）
# constraints:
#   - **只读** supervision_alerts.jsonl
#   - 时间窗过滤 + severity 阈值过滤 · 默认窗 24h · 默认严重度 ≥ warn
#   - info 级别永不触发（即使命中时间窗 · info 不是唤醒理由）
#   - 单个条目解析失败 → 跳过该行 · 不影响其他行
"""T1 · supervision_alerts 近期高严重度触发源。

数据源:
    {DATA_ROOT}/governance/supervision_alerts.jsonl
    每行 JSON · 字段：ts / severity / dimension / title / evidence_ref

severity 等级映射（数值越大越严重）:
    info=10  warn=30  error=50  alarm=60  critical=90

触发逻辑:
    在最近 `window_hours` 小时内 · 存在 severity rank >= `min_severity` rank 的条目
    → 触发 · severity 取所有命中里 rank 最大的那条

契约（`check()` 返回 dict 必含）:
    trigger_id      : "T1_supervision_alerts"
    prompt_template : "NW-SUPERVISION" (设计 §6.5 白名单预留)
    current_value   : int  · 窗口内命中条数
    threshold       : int  · 1（有一条就触发）
    severity        : str  · 命中里最严重的那一级
    window_hours    : int
    min_severity    : str
    source_path     : str
    hit_items_preview: List[Dict]  · 最多 3 条命中（{ts, severity, title, dimension}）
    params          : dict
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_WINDOW_HOURS = 24
DEFAULT_MIN_SEVERITY = "warn"
HIT_PREVIEW_MAX = 3

SEVERITY_RANK: Dict[str, int] = {
    "info": 10,
    "warn": 30,
    "warning": 30,
    "error": 50,
    "alarm": 60,
    "critical": 90,
}


def _rank(sev: Optional[str]) -> int:
    """把 severity 字符串映射到 rank · 不认识的 severity 返回 0（永不触发）."""
    if not sev:
        return 0
    return SEVERITY_RANK.get(str(sev).strip().lower(), 0)


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        # 兼容末尾 Z 和带偏移量两种 ISO 写法
        normalized = ts.replace("Z", "+00:00") if ts.endswith("Z") else ts
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        return None


def _resolve_alerts_path() -> Path:
    """解析 supervision_alerts.jsonl 路径 · 优先使用 env 驱动的 DATA_ROOT。

    修补姿态：暂不做本地/NAS 读侧择新（system_state 才需要那个逻辑，
    因为它有多进程并发写冲突；supervision_alerts 一般只由獬豸单写）。
    若以后浮面分裂问题再加择新。
    """
    from utils.env_bootstrap import bootstrap; bootstrap(verbose=False)  # C11-fix
    try:
        from utils.storage_roots import get_data_root

        return get_data_root() / "governance" / "supervision_alerts.jsonl"
    except Exception:
        # 降级：用仓库根相对路径
        return Path(__file__).resolve().parent.parent.parent.parent / "data" / "governance" / "supervision_alerts.jsonl"


def check(
    window_hours: int = DEFAULT_WINDOW_HOURS, min_severity: str = DEFAULT_MIN_SEVERITY
) -> Optional[Dict[str, Any]]:
    """检查 supervision_alerts · 触发返回 dict · 否则 None。

    错误处理（修补姿态）:
        文件不存在 / 读 IO 异常 → 返回 None（正常情况 · 无须唤醒）
        单行 JSON 解析失败 → 跳过 · 不影响其他行
        整体解析异常 → 返回 None · 让 watchman 外层保持 idle
    """
    path = _resolve_alerts_path()
    if not path.exists():
        return None

    min_rank = _rank(min_severity)
    if min_rank == 0:
        # min_severity 写错了（如 "medium" 不在映射里）→ 保守不触发
        return None

    cutoff = datetime.now(timezone.utc) - timedelta(hours=window_hours)

    hits: List[Dict[str, Any]] = []
    max_rank = 0
    max_severity: Optional[str] = None

    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            continue

        ts = _parse_iso(obj.get("ts"))
        if ts is None or ts < cutoff:
            continue

        sev = obj.get("severity")
        rank = _rank(sev)
        if rank < min_rank:
            continue

        hits.append(
            {
                "ts": obj.get("ts"),
                "severity": sev,
                "title": obj.get("title"),
                "dimension": obj.get("dimension"),
            }
        )
        if rank > max_rank:
            max_rank = rank
            max_severity = str(sev).strip().lower() if sev else None

    if not hits:
        return None

    # 按时间倒序取最多 HIT_PREVIEW_MAX 条作为预览
    hits_sorted = sorted(hits, key=lambda h: h.get("ts") or "", reverse=True)
    preview = hits_sorted[:HIT_PREVIEW_MAX]

    return {
        "trigger_id": "T1_supervision_alerts",
        "prompt_template": "NW-SUPERVISION",
        "current_value": len(hits),
        "threshold": 1,
        "severity": max_severity or min_severity,
        "window_hours": window_hours,
        "min_severity": min_severity,
        "source_path": str(path),
        "hit_items_preview": preview,
        "params": {
            "hit_count": len(hits),
            "window_hours": window_hours,
            "worst_severity": max_severity,
            "latest_hit": preview[0] if preview else None,
        },
    }
