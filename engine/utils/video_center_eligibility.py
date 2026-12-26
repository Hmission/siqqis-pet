# D-FORMAT:v1
"""视频中心准入：组合条件（流水线终态 + 人审字段）判定。

Phase 4 (v0.9.0) · 从 services/video_center_eligibility.py 上洼到 shared 层（utils/），
避免 database/bridges/governance_bridge.py（shared）硬依赖 services/（business）。

SSOT 位点: 本文件
向后兼容: services/video_center_eligibility.py 改为 thin re-export
语义基线: docs/platform/VIDEO_CENTER_ELIGIBILITY_SSOT.md
"""

from __future__ import annotations

from typing import Any, Dict, Optional

_APPROVED = frozenset(
    {
        "approved",
        "approve",
        "passed",
        "pass",
        "success",
        "ok",
        "yes",
        "通过",
        "已审",
        "已批准",
        "已同意",
    }
)


def _norm(v: Any) -> str:
    if v is None:
        return ""
    s = str(v).strip().lower()
    return s


def is_approved_token(token: str) -> bool:
    if not token:
        return False
    return token in _APPROVED


def input_data_video_center_eligible(input_data: Optional[Dict[str, Any]]) -> bool:
    """
    每个已填写的人审字段必须显式落在批准词表内；未填写则忽略（兼容无需人审的旧数据）。
    pending / rejected 等非批准值一律不准入。
    """
    if not input_data or not isinstance(input_data, dict):
        return True
    rev = _norm(input_data.get("review_status") or input_data.get("reviewStatus"))
    appr = _norm(input_data.get("approval_status") or input_data.get("approvalStatus"))
    if rev and not is_approved_token(rev):
        return False
    if appr and not is_approved_token(appr):
        return False
    return True


def execution_record_video_center_eligible(record: Optional[Dict[str, Any]]) -> bool:
    """接受 execution 文档或摘要行（含 input_data 或顶层 review 字段）。"""
    if not record or not isinstance(record, dict):
        return True
    inp = record.get("input_data")
    if isinstance(inp, str):
        try:
            import json

            inp = json.loads(inp)
        except Exception:
            inp = None
    if isinstance(inp, dict):
        merged = {**inp}
        for k in ("review_status", "approval_status"):
            if k not in merged and record.get(k) is not None:
                merged[k] = record.get(k)
        return input_data_video_center_eligible(merged)
    top = {
        "review_status": record.get("review_status"),
        "approval_status": record.get("approval_status"),
    }
    return input_data_video_center_eligible(top)


__all__ = [
    "is_approved_token",
    "input_data_video_center_eligible",
    "execution_record_video_center_eligible",
]
