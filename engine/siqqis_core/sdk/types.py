"""SIQQIS_CORE SDK 类型定义"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class RouteResult:
    ok: bool
    activation_id: str | None = None
    agent_name: str | None = None
    agent_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass
class ReturnResult:
    ok: bool
    error_code: str | None = None
    error_message: str | None = None


@dataclass
class AgentInfo:
    agent_id: str
    name: str
    description: str
    keywords: list[str] = field(default_factory=list)


@dataclass
class ManifestDict:
    ok: bool
    agent_count: int = 0
    routing_table: list[AgentInfo] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None
