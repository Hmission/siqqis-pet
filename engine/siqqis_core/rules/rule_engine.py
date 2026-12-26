"""
SIQQIS_CORE 规则引擎 — 动态组装 + 注入 + 偏离追踪。

职责：
1. 加载 agent_rules.json → 获取智能体规范
2. 选择 model_adapter → 按模型特性格式化 prompt
3. 运行 governance_gates → 硬拦截违规操作
4. 组装最终 system prompt → 注入 thinking_loop
5. 偏离追踪 → 检测模型输出是否遵循规则
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .governance_gates import GovernanceGates, GateResult
from .model_adapters import get_adapter
from . import assembly_health

logger = logging.getLogger("siqqis_core.rules.engine")

RULES_DIR = Path(__file__).resolve().parent
AGENT_RULES_PATH = RULES_DIR / "agent_rules.json"

# 只读工具集：未在册专工一律按最小权限装配（fail-closed）。
# 与 king_console.thinking_loop.READONLY_TOOLS 同义，此处内联以免循环导入。
_READONLY_FALLBACK_TOOLS = [
    "read_file",
    "list_dir",
    "grep_search",
    "glob_find",
    "search_doc_index",
    "query_knowledge_graph",
    "query_knowledge_base",
    "run_governance_check",
]


def _unregistered_stub(agent_id: str) -> Dict[str, Any]:
    """缺条目时的显式哨兵身份（B6-1）。

    铁律：绝不把缺条目解析成**另一个真实身份**。旧实现 fallback 到 nv-yao，
    连带把它的 ``write_paths=["*"]`` / ``forbidden_paths=[]`` / 自称“奴家”下发给了专工，
    是身份面与权限面的双重串号。
    """
    return {
        "name": f"未在册专工({agent_id})",
        "self_address": agent_id,
        "identity": (
            f"系统未在 agent_rules.json 登记「{agent_id}」的身份与权限边界。"
            "你现在只能只读侦查，不得写入、不得执行副作用动作。"
            "必须先向大王报告「身份未在册」，不得套用其他智能体的身份继续干活。"
        ),
        "domain": "unregistered",
        "allowed_tools": list(_READONLY_FALLBACK_TOOLS),
        "write_paths": [],
        "forbidden_paths": ["*"],
        "behavior": {
            "identity_narrative": "未在册哨兵：只读、不装懂、不串号",
            "core_pitfalls": [
                "缺身份条目时不得套用他人身份→必须明写未在册并上报",
                "未在册即无写权限→需要落码时先补 agent_rules.json 再路由",
            ],
            "output_checks": [
                "是否已向大王报告身份未在册？",
                "是否误用了其他专工的身份或权限？",
            ],
        },
        "preferred_model_recon": "sub_brain",
        "preferred_model_exec": "sub_brain",
    }


class RuleEngine:
    """SIQQIS_CORE 原生规则引擎。"""

    def __init__(self):
        self._agent_rules = self._load_agent_rules()
        self._gates = GovernanceGates()
        self._deviation_log: List[Dict[str, Any]] = []

    def _load_agent_rules(self) -> Dict[str, Any]:
        try:
            return json.loads(AGENT_RULES_PATH.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning("加载 agent_rules.json 失败: %s", e)
            return {"global_rules": {}, "agents": {}}

    @property
    def global_rules(self) -> Dict[str, Any]:
        return self._agent_rules.get("global_rules", {})

    def get_agent_config(self, agent_id: str) -> Dict[str, Any]:
        return self._agent_rules.get("agents", {}).get(agent_id, {})

    def build_system_prompt(
        self,
        agent_id: str,
        model_config_id: str,
        phase: str,
        base_context: str = "",
    ) -> str:
        """组装最终 system prompt。

        flow: SKILL核心段 + base_context + tool_instructions
              → agent_rules + global_rules → model_adapter.wrap → 最终 prompt
        """
        agent_config = self.get_agent_config(agent_id)
        degradation = ""
        if not agent_config:
            # B6-1：缺条目 → 显式哨兵（最小权限）+ prompt 内可见标记 + 落盘留痕。
            # 禁止静默借用 nv-yao 的身份与权限。
            agent_config = _unregistered_stub(agent_id)
            degradation = assembly_health.marker("B6-1_missing_agent_rules", agent_id)
            assembly_health.record(
                agent_id,
                "B6-1_missing_agent_rules",
                detail="agent_rules.json 无该专工条目，已按只读哨兵装配（不串他人身份）",
            )
            logger.error(
                "[B6-1] agent_rules.json 缺条目: %s → 只读哨兵装配（请补登或修正路由）", agent_id
            )

        adapter = get_adapter(model_config_id)

        skill_core = self._get_skill_core(agent_id, model_config_id)
        context_parts = []
        if degradation:
            context_parts.append(degradation)
        if skill_core:
            context_parts.append(f"[智能体特征]\n{skill_core}")
        if base_context:
            context_parts.append(base_context)

        allowed_tools = agent_config.get("allowed_tools", [])
        if phase == "recon":
            from king_console.thinking_loop import READONLY_TOOLS

            allowed_tools = [t for t in allowed_tools if t in READONLY_TOOLS]

        tool_instructions = adapter.format_tool_instructions(allowed_tools)
        context_parts.append(tool_instructions)
        full_context = "\n\n".join(context_parts)

        prompt = adapter.wrap_system_prompt(
            base_rules=full_context,
            agent_rules=agent_config,
            phase=phase,
            global_rules=self.global_rules,
        )

        return prompt

    @staticmethod
    def _get_skill_core(agent_id: str, model_config_id: str = "") -> str:
        """从 SKILL.md 按节装配领域知识（L2）。

        失败不再静默归零：读不到/报错必须留痕（B6-2），否则专工会在
        没有任何领域知识的情况下看似正常地上岗。
        """
        try:
            from king_console.tools.agent_skill import extract_skill_core

            return extract_skill_core(agent_id, model_id=model_config_id)
        except Exception as e:
            logger.warning("[B6-2] extract_skill_core 异常 %s: %s", agent_id, e)
            try:
                assembly_health.record(
                    agent_id,
                    "B6-2_skill_core_error",
                    detail=f"抽取器异常: {type(e).__name__}: {e}",
                )
            except Exception:  # 留痕再失败也不得影响装配
                pass
            return ""

    def check_tool_permission(
        self,
        agent_id: str,
        tool_name: str,
        file_path: str = "",
        phase: str = "recon",
        has_confirmation: bool = False,
        governance_score: int = 100,
    ) -> Tuple[bool, str]:
        """检查智能体是否有权使用某工具操作某路径。

        Returns: (allowed, reason)
        """
        agent_config = self.get_agent_config(agent_id)

        if agent_config:
            allowed_tools = agent_config.get("allowed_tools", [])
            if tool_name not in allowed_tools:
                return False, f"智能体 {agent_id} 不允许使用工具 {tool_name}"

            if file_path and tool_name in {"write_file", "edit_file"}:
                write_paths = agent_config.get("write_paths", [])
                forbidden_paths = agent_config.get("forbidden_paths", [])

                for fp in forbidden_paths:
                    if fp and fp in file_path:
                        return False, f"智能体 {agent_id} 禁止写入路径 {fp}"

                if write_paths != ["*"]:
                    path_ok = any(wp in file_path for wp in write_paths if wp)
                    if not path_ok:
                        return False, f"智能体 {agent_id} 只能写入 {write_paths}"

        allowed, results = self._gates.run_all_gates(
            tool_name=tool_name,
            file_path=file_path,
            phase=phase,
            has_confirmation=has_confirmation,
            governance_score=governance_score,
        )

        if not allowed:
            blocked = [r for r in results if not r.allowed]
            return False, blocked[0].reason if blocked else "门禁拦截"

        return True, "放行"

    def check_response_deviation(
        self,
        agent_id: str,
        response: str,
    ) -> List[Dict[str, str]]:
        """检测模型输出是否偏离规则。

        检测项：
        1. 是否用中文回复
        2. 是否贴了代码（大段 ``` 代码块）
        3. 是否有口述引用块（> 开头）
        4. 是否超字数限制
        5. 是否使用了正确自称
        """
        deviations = []
        global_rules = self.global_rules
        stripped = response.strip()

        if global_rules.get("language") == "zh-CN":
            cn_chars = len(re.findall(r"[\u4e00-\u9fff]", response))
            total_chars = len(stripped)
            if total_chars > 20 and cn_chars / max(total_chars, 1) < 0.1:
                deviations.append(
                    {
                        "rule": "language",
                        "expected": "zh-CN",
                        "actual": f"中文占比 {cn_chars}/{total_chars} < 10%",
                    }
                )

        if global_rules.get("no_code_in_response"):
            code_blocks = re.findall(r"```[\s\S]{50,}?```", response)
            if len(code_blocks) > 2:
                deviations.append(
                    {
                        "rule": "no_code_in_response",
                        "expected": "面向决策者，不贴代码",
                        "actual": f"检测到 {len(code_blocks)} 个代码块",
                    }
                )

        output_fmt = global_rules.get("output_format")
        if isinstance(output_fmt, dict):
            if stripped and not stripped.startswith(">"):
                deviations.append(
                    {
                        "rule": "output_format_opening",
                        "expected": "回复必须以 > 引用块口述摘要开头",
                        "actual": f"开头为: {stripped[:30]}...",
                    }
                )

            max_chars = output_fmt.get("max_chars", 600)
            actual_len = len(stripped)
            if actual_len > max_chars * 1.5:
                deviations.append(
                    {
                        "rule": "output_format_length",
                        "expected": f"全文≤{max_chars}字",
                        "actual": f"实际{actual_len}字，超出{int(actual_len/max_chars*100-100)}%",
                    }
                )

        agent_config = self.get_agent_config(agent_id)
        if agent_config:
            self_addr = agent_config.get("self_address", "")
            if self_addr and len(stripped) > 50:
                if self_addr not in stripped:
                    deviations.append(
                        {
                            "rule": "self_address",
                            "expected": f"使用自称「{self_addr}」",
                            "actual": f"回复中未出现自称「{self_addr}」",
                        }
                    )

        if deviations:
            self._deviation_log.append(
                {
                    "agent_id": agent_id,
                    "deviations": deviations,
                }
            )

        return deviations

    def get_deviation_summary(self) -> Dict[str, Any]:
        """获取偏离统计摘要。"""
        total = len(self._deviation_log)
        by_agent = {}
        for entry in self._deviation_log:
            aid = entry.get("agent_id", "unknown")
            by_agent[aid] = by_agent.get(aid, 0) + 1
        return {
            "total_deviations": total,
            "by_agent": by_agent,
            "recent": self._deviation_log[-5:] if self._deviation_log else [],
        }

    def record_cost(self, session_id: str, cost_usd: float) -> None:
        self._gates.record_cost(session_id, cost_usd)

    def mine_automation_patterns(self, days: int = 14) -> List[Dict[str, Any]]:
        """Wave 50: 从 gov.routing_events 挖掘自动化候选模式。

        按 (trigger_context, agent_id, outcome) 聚合，频率 ≥5 且成功率 ≥80% → candidate_automation。
        trigger_context 从 execution_trace.phase 或 agent_id 推断。
        """
        try:
            from scripts.database.gov_db_utils import get_routing_events_for_mining

            rows = get_routing_events_for_mining(days=days)
        except Exception as e:
            logger.warning("mine_automation_patterns 读取 routing_events 失败: %s", e)
            return []

        # 仅分析 action='return' 的事件（完成一次路由闭环）
        returns = [r for r in rows if (r.get("action") or "").lower() == "return"]
        if not returns:
            return []

        # 聚合: (trigger_context, agent_id) -> {total, success}
        agg: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for r in returns:
            et = r.get("execution_trace") or {}
            trigger = (et.get("phase") or et.get("summary", "")[:50] or "default").strip() or "default"
            agent_id = (r.get("agent_id") or "unknown").strip()
            outcome = (r.get("status") or "unknown").lower()
            success = outcome in ("success", "ok", "completed")
            key = (trigger, agent_id)
            if key not in agg:
                agg[key] = {"trigger_context": trigger, "agent_id": agent_id, "total": 0, "success": 0}
            agg[key]["total"] += 1
            if success:
                agg[key]["success"] += 1

        # 筛选: 频率 ≥5 且成功率 ≥80%
        candidates = []
        for v in agg.values():
            total = v["total"]
            success = v["success"]
            if total >= 5 and (success / total) >= 0.8:
                candidates.append(
                    {
                        "trigger_context": v["trigger_context"],
                        "agent_id": v["agent_id"],
                        "total": total,
                        "success": success,
                        "success_rate": round(success / total, 2),
                    }
                )
        return candidates


_engine_instance: Optional[RuleEngine] = None


def get_rule_engine() -> RuleEngine:
    """获取单例规则引擎。"""
    global _engine_instance
    if _engine_instance is None:
        _engine_instance = RuleEngine()
    return _engine_instance
