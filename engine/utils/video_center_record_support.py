"""视频中心 execution 记录辅助：统一维护置顶元数据、排序键与 input_data 合并逻辑。

Phase 4 (v0.9.0) · 从 services/video_center_record_support.py 上洼到 shared 层（utils/），
避免 database/bridges/governance_bridge.py（shared）硬依赖 services/（business）。

SSOT 位点: 本文件
向后兼容: services/video_center_record_support.py 改为 thin re-export
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

VIDEO_CENTER_META_KEY = "video_center"


def _coerce_input_data(record: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(record, dict):
        return {}
    raw = record.get("input_data")
    return dict(raw) if isinstance(raw, dict) else {}


def _coerce_video_center_meta(record: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    input_data = _coerce_input_data(record)
    raw = input_data.get(VIDEO_CENTER_META_KEY)
    return dict(raw) if isinstance(raw, dict) else {}


def _parse_iso_timestamp(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("Z", "+00:00")
    if not text:
        return 0.0
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def extract_video_center_pin_state(record: Optional[Dict[str, Any]]) -> Tuple[bool, str]:
    if isinstance(record, dict):
        top_level_pin = record.get("video_center_is_pinned")
        if top_level_pin is not None:
            return bool(top_level_pin), str(record.get("video_center_pinned_at") or "").strip()
    meta = _coerce_video_center_meta(record)
    return bool(meta.get("is_pinned")), str(meta.get("pinned_at") or "").strip()


def merge_video_center_input_data(
    input_data: Optional[Dict[str, Any]],
    *,
    is_pinned: Optional[bool] = None,
    pinned_at: Optional[str] = None,
) -> Dict[str, Any]:
    merged = dict(input_data) if isinstance(input_data, dict) else {}
    meta = dict(merged.get(VIDEO_CENTER_META_KEY) or {})
    if is_pinned is not None:
        meta["is_pinned"] = bool(is_pinned)
    if pinned_at is not None:
        meta["pinned_at"] = str(pinned_at or "").strip()
    merged[VIDEO_CENTER_META_KEY] = meta
    return merged


def apply_video_center_pin_state(
    record: Optional[Dict[str, Any]],
    *,
    is_pinned: bool,
    pinned_at: Optional[str] = None,
) -> Dict[str, Any]:
    updated = dict(record) if isinstance(record, dict) else {}
    updated["input_data"] = merge_video_center_input_data(
        updated.get("input_data"),
        is_pinned=is_pinned,
        pinned_at=pinned_at if is_pinned else "",
    )
    return updated


def video_center_sort_key(record: Optional[Dict[str, Any]]) -> Tuple[int, float, float]:
    is_pinned, pinned_at = extract_video_center_pin_state(record)
    primary_time = _parse_iso_timestamp(pinned_at) if is_pinned else 0.0
    fallback_time = max(
        _parse_iso_timestamp((record or {}).get("completed_at")),
        _parse_iso_timestamp((record or {}).get("started_at")),
    )
    return (0 if is_pinned else 1, -primary_time, -fallback_time)


__all__ = [
    "VIDEO_CENTER_META_KEY",
    "extract_video_center_pin_state",
    "merge_video_center_input_data",
    "apply_video_center_pin_state",
    "video_center_sort_key",
]
