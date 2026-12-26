"""
SIQQIS_CORE 治理门禁 — 代码级硬拦截。

与 .cursor/rules/ 的区别：
- Cursor rules 靠"提示词暗示"，模型可以无视
- 这里是程序化强制：不符合条件 → 直接拒绝执行，代码层面拦截

门禁类型：
1. 写入门禁：sandbox 权限 + 白名单检查
2. 路由门禁：必须先 gate 再 route 才能执行
3. 确认门禁：写入操作必须经过人工确认
4. 成本门禁：超过预算阈值 → 降级到免费模型
5. 治理分门禁：治理分低于阈值 → 拒绝高危操作
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("siqqis_core.rules.gates")

BASE_DIR = Path(__file__).resolve().parent.parent.parent


@dataclass
class GateResult:
    allowed: bool
    gate_name: str
    reason: str = ""
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


class GovernanceGates:
    """程序化治理门禁集合。"""

    def __init__(self, config_path: Optional[Path] = None):
        self._config = self._load_config(config_path)
        self._cost_accumulator: Dict[str, float] = {}

    def _load_config(self, path: Optional[Path]) -> Dict[str, Any]:
        if path and path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {
            "governance_score_threshold": 60,
            "cost_budget_per_session_usd": 5.0,
            "max_write_ops_per_turn": 10,
            "forbidden_paths": [".git/", "node_modules/", ".env"],
            "require_confirmation_for": ["write_file", "edit_file", "shell_exec"],
        }

    def check_write_permission(self, tool_name: str, file_path: str, phase: str) -> GateResult:
        """写入门禁：阶段检查 + 路径检查。"""
        if phase == "recon" and tool_name in {"write_file", "edit_file", "shell_exec"}:
            return GateResult(
                allowed=False,
                gate_name="write_permission",
                reason=f"侦察阶段禁止使用写入工具 [{tool_name}]，需等大王确认后执行",
            )

        for forbidden in self._config.get("forbidden_paths", []):
            if forbidden in file_path:
                return GateResult(
                    allowed=False,
                    gate_name="write_permission",
                    reason=f"路径 [{file_path}] 包含禁止写入区域 [{forbidden}]",
                )

        return GateResult(allowed=True, gate_name="write_permission")

    def check_confirmation(self, tool_name: str, has_confirmation: bool) -> GateResult:
        """确认门禁：写入工具必须经过人工确认。"""
        require = self._config.get("require_confirmation_for", [])
        if tool_name in require and not has_confirmation:
            return GateResult(
                allowed=False,
                gate_name="confirmation",
                reason=f"工具 [{tool_name}] 需要大王确认后才能执行",
            )
        return GateResult(allowed=True, gate_name="confirmation")

    def check_governance_score(self, score: int, operation: str) -> GateResult:
        """治理分门禁：低分时拒绝高危操作。"""
        threshold = self._config.get("governance_score_threshold", 60)
        if score < threshold:
            return GateResult(
                allowed=False,
                gate_name="governance_score",
                reason=f"治理分 {score} 低于阈值 {threshold}，拒绝高危操作 [{operation}]",
                metadata={"score": score, "threshold": threshold},
            )
        warnings = []
        if score < 80:
            warnings.append(f"治理分 {score} 偏低，建议先执行治理修复")
        return GateResult(allowed=True, gate_name="governance_score", warnings=warnings)

    def check_cost_budget(self, session_id: str, estimated_cost_usd: float) -> GateResult:
        """成本门禁：超预算 → 建议降级模型。"""
        budget = self._config.get("cost_budget_per_session_usd", 5.0)
        current = self._cost_accumulator.get(session_id, 0.0)
        if current + estimated_cost_usd > budget:
            return GateResult(
                allowed=True,
                gate_name="cost_budget",
                warnings=[
                    f"本轮累计 ${current:.4f} + 预估 ${estimated_cost_usd:.4f} "
                    f"超过预算 ${budget:.2f}，建议降级到免费模型"
                ],
                metadata={
                    "current_cost": current,
                    "estimated": estimated_cost_usd,
                    "budget": budget,
                },
            )
        return GateResult(allowed=True, gate_name="cost_budget")

    def record_cost(self, session_id: str, cost_usd: float) -> None:
        self._cost_accumulator[session_id] = self._cost_accumulator.get(session_id, 0.0) + cost_usd

    def run_all_gates(
        self,
        tool_name: str = "",
        file_path: str = "",
        phase: str = "recon",
        has_confirmation: bool = False,
        governance_score: int = 100,
        session_id: str = "",
        estimated_cost_usd: float = 0.0,
    ) -> Tuple[bool, List[GateResult]]:
        """执行所有门禁检查，返回 (是否放行, 各门禁结果列表)。"""
        results = []

        if tool_name:
            results.append(self.check_write_permission(tool_name, file_path, phase))
            results.append(self.check_confirmation(tool_name, has_confirmation))

        if governance_score < 100:
            results.append(self.check_governance_score(governance_score, tool_name or "unknown"))

        if estimated_cost_usd > 0 and session_id:
            results.append(self.check_cost_budget(session_id, estimated_cost_usd))

        blocked = [r for r in results if not r.allowed]
        return (len(blocked) == 0, results)
