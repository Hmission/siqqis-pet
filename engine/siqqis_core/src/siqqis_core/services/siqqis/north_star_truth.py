"""Truth-preserving North Star color resolution."""

from __future__ import annotations


def resolve_governance_status(score: float, failed: int, trend: str) -> str:
    if score >= 85 and failed == 0 and trend != "declining":
        return "healthy"
    if score >= 70:
        return "warning"
    return "critical"


def resolve_north_star_color(*statuses: str) -> str:
    values = {str(status or "unknown") for status in statuses}
    if "critical" in values:
        return "red"
    if values & {"warning", "degraded", "broken", "unknown"}:
        return "yellow"
    if "partial" in values:
        return "amber"
    if values <= {"healthy", "clear"}:
        return "green"
    return "amber"