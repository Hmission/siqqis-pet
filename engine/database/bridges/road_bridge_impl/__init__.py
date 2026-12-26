"""road_bridge_impl — Phase 7: RoadBridge assembled from mixins."""

from __future__ import annotations

import logging

from ..common import _is_db

logger = logging.getLogger(__name__)

from ._parts._segments import RoadBridgeSegmentsMixin
from ._parts._inspections import RoadBridgeInspectionsMixin
from ._parts._detections import RoadBridgeDetectionsMixin
from ._parts._annotations import RoadBridgeAnnotationsMixin
from ._parts._pci_history import RoadBridgePciHistoryMixin
from ._parts._funding import RoadBridgeFundingMixin


class _RoadBridge(
    RoadBridgeSegmentsMixin,
    RoadBridgeInspectionsMixin,
    RoadBridgeDetectionsMixin,
    RoadBridgeAnnotationsMixin,
    RoadBridgePciHistoryMixin,
    RoadBridgeFundingMixin,
):
    """Road 域 PostgreSQL 桥。Phase 7 — 方法分散在 _parts/ 各 mixin 中。"""

    def _require_db(self) -> None:
        if not _is_db():
            raise RuntimeError("RoadBridge 需要 STORAGE_BACKEND=postgres 与 DATABASE_URL")

    def list_inspection_plans(self) -> list:
        """Demo seed: 4条巡检计划。"""
        return [
            {"id":"plan-001","segment_id":"seg-001","segment_name":"G30连霍高速 K1200-K1210","cycle_months":3,"mode":"auto","sample_rate":30,"next_date":"2026-09-15","status":"active"},
            {"id":"plan-002","segment_id":"seg-004","segment_name":"G15沈海高速 K300-K310 (广东段)","cycle_months":1,"mode":"manual","sample_rate":100,"next_date":"2026-08-01","status":"active"},
            {"id":"plan-003","segment_id":"seg-010","segment_name":"G318国道 K5300-K5310 (川藏线)","cycle_months":2,"mode":"drone","sample_rate":50,"next_date":"2026-08-20","status":"active"},
            {"id":"plan-004","segment_id":"seg-005","segment_name":"G4京港澳高速 K800-K810 (河北段)","cycle_months":6,"mode":"auto","sample_rate":20,"next_date":"2026-12-01","status":"pending"},
        ]

    def list_models(self) -> list:
        """Demo seed: 2个检测模型。"""
        return [
            {"id":"model-v2.1","name":"道路病害检测 v2.1","version":"2.1","status":"active","algorithm":"YOLOv8","disease_classes":11,"description":"基于 YOLOv8 + JTG 5210-2018 11类病害分类。支持沥青/水泥路面。"},
            {"id":"model-v3.0-beta","name":"道路病害检测 v3.0-beta","version":"3.0-beta","status":"testing","algorithm":"YOLOv10","disease_classes":13,"description":"升级版，新增无人机影像适配、夜间检测能力增强、裂缝宽度自动测量。"},
        ]
