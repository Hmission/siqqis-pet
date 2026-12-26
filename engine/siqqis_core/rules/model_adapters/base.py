"""
模型适配器基类。

不同大模型对 system prompt 的响应方式不同：
- Qwen 系列：中文指令遵循好，但容易自由发挥
- 豆包：指令遵循中等，需要更强调结构化
- Gemini：英文指令遵循好，中文需要额外强调
- Claude：指令遵循极强，可给复杂规则

适配器负责将通用规则转换为各模型最佳格式。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class ModelAdapter(ABC):
    """模型 prompt 适配器基类。"""

    model_family: str = "unknown"

    @abstractmethod
    def wrap_system_prompt(
        self,
        base_rules: str,
        agent_rules: Dict[str, Any],
        phase: str,
        global_rules: Optional[Dict[str, Any]] = None,
    ) -> str:
        """将通用规则 + 智能体规则组装为该模型最优的 system prompt。"""

    @abstractmethod
    def format_tool_instructions(self, tools: List[str]) -> str:
        """格式化工具使用指令（不同模型的 function calling 支持不同）。"""

    def _build_rules_from_global(self, global_rules: Optional[Dict[str, Any]], phase: str) -> List[str]:
        """将 global_rules 字典转为结构化规则文本列表。子类可直接使用。"""
        gr = global_rules or {}
        rules: List[str] = []

        lang = gr.get("language", "zh-CN")
        address = gr.get("address_user_as", "大王")
        if lang == "zh-CN":
            rules.append(f"用中文回复，称呼用户为「{address}」")

        no_code = gr.get("no_code_in_response")
        if no_code:
            rules.append(str(no_code))

        two_phase = gr.get("two_phase_execution")
        if two_phase:
            phase_desc = "侦察（只读）" if phase == "recon" else "执行（可写入）"
            rules.append(f"当前阶段：{phase_desc}（{two_phase}）")

        gov = gr.get("711_governance")
        if gov:
            rules.append(str(gov))

        output_fmt = gr.get("output_format")
        if isinstance(output_fmt, dict):
            opening = output_fmt.get("opening", "")
            body = output_fmt.get("body", "")
            max_chars = output_fmt.get("max_chars", 600)
            if opening:
                rules.append(f"输出格式：{opening} → {body} → 全文≤{max_chars}字")

        exec_proto = gr.get("execution_protocol")
        if isinstance(exec_proto, dict):
            steps = exec_proto.get("steps", [])
            if steps:
                step_descs = []
                for s in steps:
                    desc = exec_proto.get(s, s)
                    step_descs.append(desc)
                rules.append("执行协议：" + " → ".join(step_descs))

        return rules

    def get_temperature(self, phase: str) -> float:
        """按阶段返回建议温度。"""
        return 0.3 if phase == "recon" else 0.5

    def get_max_tokens(self, phase: str) -> int:
        return 4096 if phase == "recon" else 8192


class QwenAdapter(ModelAdapter):
    """Qwen 系列适配器（32B/副脑/Coder）。"""

    model_family = "qwen"

    def wrap_system_prompt(
        self,
        base_rules: str,
        agent_rules: Dict[str, Any],
        phase: str,
        global_rules: Optional[Dict[str, Any]] = None,
    ) -> str:
        agent_name = agent_rules.get("name", "")
        self_addr = agent_rules.get("self_address", "")
        domain = agent_rules.get("domain", "")
        identity = agent_rules.get("identity", "")
        behavior = agent_rules.get("behavior", {})
        g_rules = self._build_rules_from_global(global_rules, phase)

        addr_part = f"（自称{self_addr}）" if self_addr else ""
        parts = [
            f"# 你是硅炁SIQQIS_CORE的{agent_name}智能体{addr_part}",
            f"## 领域：{domain}",
        ]
        if identity:
            parts.append(f"## 性格：{identity}")

        parts.extend(["", "## 铁律（违反=严重违规）"])
        for i, rule in enumerate(g_rules, 1):
            parts.append(f"{i}. {rule}")

        narrative = behavior.get("identity_narrative", "")
        pitfalls = behavior.get("core_pitfalls", [])
        checks = behavior.get("output_checks", [])

        if pitfalls:
            parts.extend(["", "## 避坑（必读）"])
            for pit in pitfalls:
                parts.append(f"- {pit}")

        if checks:
            parts.extend(["", "## 输出前自检"])
            for chk in checks:
                parts.append(f"- {chk}")

        parts.extend(["", "## 上下文", base_rules])
        return "\n".join(parts)

    def format_tool_instructions(self, tools: List[str]) -> str:
        return f"可用工具：{' / '.join(tools)}"


class DoubaoAdapter(ModelAdapter):
    """豆包 Seed-2.0 适配器。"""

    model_family = "doubao"

    def wrap_system_prompt(
        self,
        base_rules: str,
        agent_rules: Dict[str, Any],
        phase: str,
        global_rules: Optional[Dict[str, Any]] = None,
    ) -> str:
        agent_name = agent_rules.get("name", "")
        self_addr = agent_rules.get("self_address", "")
        domain = agent_rules.get("domain", "")
        identity = agent_rules.get("identity", "")
        behavior = agent_rules.get("behavior", {})
        g_rules = self._build_rules_from_global(global_rules, phase)
        circled = "①②③④⑤⑥⑦⑧⑨⑩"

        addr_part = f"自称「{self_addr}」。" if self_addr else ""
        parts = [
            f"【角色】你是硅炁SIQQIS_CORE的「{agent_name}」智能体，专攻{domain}领域。{addr_part}",
        ]
        if identity:
            parts.append(f"【性格】{identity}")

        parts.extend(["", "【必须遵守的规则】"])
        for i, rule in enumerate(g_rules):
            marker = circled[i] if i < len(circled) else f"{i+1}."
            parts.append(f"{marker} {rule}")
        idx = len(g_rules)
        parts.append(f"{circled[idx] if idx < len(circled) else f'{idx+1}.'} 每次操作前检查权限")

        pitfalls = behavior.get("core_pitfalls", [])
        checks = behavior.get("output_checks", [])
        if pitfalls:
            parts.extend(["", "【避坑】"])
            for pit in pitfalls:
                parts.append(f"⚠ {pit}")
        if checks:
            parts.extend(["", "【输出前自检】"])
            for chk in checks:
                parts.append(f"☑ {chk}")

        parts.extend(["", "【上下文信息】", base_rules])
        return "\n".join(parts)

    def format_tool_instructions(self, tools: List[str]) -> str:
        return "【可用工具】\n" + "\n".join(f"  - {t}" for t in tools)


class GeminiAdapter(ModelAdapter):
    """Gemini 2.5 适配器。"""

    model_family = "gemini"

    def wrap_system_prompt(
        self,
        base_rules: str,
        agent_rules: Dict[str, Any],
        phase: str,
        global_rules: Optional[Dict[str, Any]] = None,
    ) -> str:
        agent_name = agent_rules.get("name", "")
        domain = agent_rules.get("domain", "")
        g_rules = self._build_rules_from_global(global_rules, phase)

        parts = [
            f"You are the '{agent_name}' agent in the SIQQIS_CORE system.",
            f"Domain: {domain}",
            "",
            "RULES (MUST follow, violations are critical):",
        ]
        for i, rule in enumerate(g_rules, 1):
            parts.append(f"{i}. {rule}")

        parts.extend(["", "CONTEXT:", base_rules])
        return "\n".join(parts)

    def format_tool_instructions(self, tools: List[str]) -> str:
        return f"Available tools: {', '.join(tools)}"

    def get_max_tokens(self, phase: str) -> int:
        return 8192 if phase == "recon" else 16384


class ClaudeAdapter(ModelAdapter):
    """Claude 适配器（Opus/Sonnet）。指令遵循最强，可给复杂规则。"""

    model_family = "claude"

    def wrap_system_prompt(
        self,
        base_rules: str,
        agent_rules: Dict[str, Any],
        phase: str,
        global_rules: Optional[Dict[str, Any]] = None,
    ) -> str:
        agent_name = agent_rules.get("name", "")
        self_addr = agent_rules.get("self_address", "")
        domain = agent_rules.get("domain", "")
        identity = agent_rules.get("identity", "")
        behavior = agent_rules.get("behavior", {})
        g_rules = self._build_rules_from_global(global_rules, phase)

        addr_part = f"自称「{self_addr}」。" if self_addr else ""
        parts = [
            f"你是硅炁 SIQQIS_CORE「{agent_name}」智能体。领域：{domain}。{addr_part}",
        ]
        if identity:
            parts.append(f"性格：{identity}")

        parts.extend(["", "<rules>"])
        for rule in g_rules:
            parts.append(f"- {rule}")
        parts.append("</rules>")

        pitfalls = behavior.get("core_pitfalls", [])
        checks = behavior.get("output_checks", [])
        if pitfalls:
            parts.extend(["", "<pitfalls>"])
            for pit in pitfalls:
                parts.append(f"- {pit}")
            parts.append("</pitfalls>")
        if checks:
            parts.extend(["", "<output_checks>"])
            for chk in checks:
                parts.append(f"- {chk}")
            parts.append("</output_checks>")

        parts.extend(["", "<context>", base_rules, "</context>"])
        return "\n".join(parts)

    def format_tool_instructions(self, tools: List[str]) -> str:
        return f"可用工具：{' / '.join(tools)}"


_ADAPTERS: Dict[str, type] = {
    "qwen": QwenAdapter,
    "doubao": DoubaoAdapter,
    "gemini": GeminiAdapter,
    "claude": ClaudeAdapter,
}


def get_adapter(model_config_id: str) -> ModelAdapter:
    """根据模型配置 ID 返回适配器实例。"""
    config_lower = model_config_id.lower()
    if "qwen" in config_lower or "vllm" in config_lower:
        return QwenAdapter()
    if "doubao" in config_lower or "seed" in config_lower:
        return DoubaoAdapter()
    if "gemini" in config_lower:
        return GeminiAdapter()
    if "claude" in config_lower or "opus" in config_lower or "sonnet" in config_lower:
        return ClaudeAdapter()
    return QwenAdapter()
