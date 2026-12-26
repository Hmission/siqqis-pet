"""SIQQIS_CORE 系统健康探针 — 快速检查 OS 各子系统状态

用法:
    from siqqis_core.utils.health_probe import probe_all
    result = probe_all()
"""

from __future__ import annotations

import importlib
import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ProbeResult:
    subsystem: str
    status: str  # "ok" | "degraded" | "down"
    latency_ms: float
    detail: Optional[str] = None


@dataclass
class HealthReport:
    timestamp: float = field(default_factory=time.time)
    results: list[ProbeResult] = field(default_factory=list)

    @property
    def overall(self) -> str:
        statuses = [r.status for r in self.results]
        if all(s == "ok" for s in statuses):
            return "healthy"
        if any(s == "down" for s in statuses):
            return "critical"
        return "degraded"

    def summary(self) -> str:
        lines = [f"SIQQIS_CORE Health: {self.overall.upper()}"]
        for r in self.results:
            icon = {"ok": "✅", "degraded": "⚠️", "down": "❌"}.get(r.status, "?")
            lines.append(f"  {icon} {r.subsystem}: {r.status} ({r.latency_ms:.0f}ms)")
            if r.detail:
                lines.append(f"     {r.detail}")
        return "\n".join(lines)


def _probe_import(module_path: str, subsystem: str) -> ProbeResult:
    """探测一个模块是否可导入。"""
    t0 = time.perf_counter()
    try:
        importlib.import_module(module_path)
        return ProbeResult(
            subsystem=subsystem,
            status="ok",
            latency_ms=(time.perf_counter() - t0) * 1000,
        )
    except Exception as e:
        return ProbeResult(
            subsystem=subsystem,
            status="down",
            latency_ms=(time.perf_counter() - t0) * 1000,
            detail=str(e)[:120],
        )


def probe_all() -> HealthReport:
    """探测 SIQQIS_CORE 所有核心子系统。"""
    report = HealthReport()

    checks = [
        ("siqqis_core.agents", "智能体系统"),
        ("siqqis_core.services", "核心服务"),
        ("siqqis_core.database.storage_bridge", "数据层(StorageBridge)"),
        ("siqqis_core.scripts.agent.agent_router", "路由器"),
        ("siqqis_core.scripts.hooks", "钩子系统"),
        ("siqqis_core.api_gateway.gateway", "API网关"),
        ("siqqis_core.pipeline.pipeline_engine", "DAG执行引擎"),
        ("siqqis_core.config.loader", "配置加载器"),
        ("siqqis_core.cli", "CLI入口"),
    ]

    for module_path, name in checks:
        report.results.append(_probe_import(module_path, name))

    return report


if __name__ == "__main__":
    r = probe_all()
    print(r.summary())
