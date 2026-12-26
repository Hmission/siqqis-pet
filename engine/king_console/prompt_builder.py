"""
统一 Prompt 构建器 — think-stream 和 ask 通道共用。

调用链：context_711.build_system_context → rule_engine.build_system_prompt
         （含 global_rules + SKILL 核心段 + 模型适配）

两通道差异仅在于：
- think-stream：phase 可为 recon/exec，工具指令由 rule_engine 处理
- ask：phase 固定为 recon，额外可拼接意图模板
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger("king_console.prompt_builder")

__siqqis_core_manifest__ = {
    "dimension": "memory_bus",
    "capabilities": [
        {
            "id": "prompt_builder",
            "type": "function",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "king_console/prompt_builder.py"},
            "upstream": ["scripts/agent/memory_bus.py"],
            "downstream": [],
            "downstream": ["king_console/server_governance.py", "king_console/server_llm.py", "king_console/thinking_loop.py"],
        }
    ]
}

_rule_engine = None
_rule_engine_loaded = False


def _ensure_rule_engine():
    global _rule_engine, _rule_engine_loaded
    if _rule_engine_loaded:
        return _rule_engine
    _rule_engine_loaded = True
    try:
        from siqqis_core.rules.rule_engine import get_rule_engine
        _rule_engine = get_rule_engine()
    except Exception as e:
        logger.warning("rule_engine 不可用: %s", e)
    return _rule_engine


def build_unified_prompt(
    agent_id: str,
    model_id: str = "sub_brain",
    phase: str = "recon",
    task_hint: str = "",
    extra_context: str = "",
    trace_id: str = "",
    intent_id: str = "",
) -> Optional[str]:
    """统一构建 system prompt。

    Returns: 组装好的 system prompt，或 None（rule_engine 不可用时）。
    """
    engine = _ensure_rule_engine()
    if not engine:
        return None

    resolved_model_id = model_id
    try:
        from services.model_router import resolve_model_alias

        resolved_model_id = resolve_model_alias(model_id)
    except Exception:
        resolved_model_id = model_id

    # KG intent: skip full context_711
    if intent_id == "kg_query":
        base_ctx = ""
        try:
            from king_console.context_711 import Context711Manager
            mgr = Context711Manager()
            pid = mgr._project_identity()
            if pid:
                base_ctx = pid + "\n\n[KG mode] model: " + resolved_model_id
        except Exception:
            base_ctx = "[OneTake VACE KG Navigator]\n[KG mode] model: " + resolved_model_id
        if extra_context:
            base_ctx = base_ctx + "\n\n" + extra_context if base_ctx else extra_context
        try:
            return engine.build_system_prompt(agent_id=agent_id, model_config_id=resolved_model_id, phase=phase, base_context=base_ctx)
        except Exception as e:
            logger.warning("KG prompt build failed: %%s", e)
            return None

    base_ctx = ""
    try:
        from king_console.context_711 import Context711Manager
        mgr = Context711Manager()
        base_ctx = mgr.build_system_context(
            agent_id=agent_id,
            task_hint=task_hint,
            model_config=resolved_model_id,
            phase=phase,
            trace_id=trace_id,
        )
    except Exception as e:
        logger.warning("context_711 构建失败（不阻塞）: %s", e)

    # 9D Memory Bus：注入记忆包到 system prompt
    try:
        from scripts.agent.memory_bus import assemble_memory_package, format_for_prompt
        tid = (trace_id or "").strip()
        mem_pkg = assemble_memory_package(
            agent_id=agent_id,
            trace_id=tid,
            env="console",
            task_hint=task_hint,
        )
        mem_text = format_for_prompt(mem_pkg, env="console")
        if mem_text:
            base_ctx = f"{base_ctx}\n\n[九维记忆总线]\n{mem_text}" if base_ctx else f"[九维记忆总线]\n{mem_text}"
    except Exception as e:
        logger.warning("memory_bus 装填失败（不阻塞）: %s", e)

    try:
        from king_console.session_context_bridge import load_session_bridge_text

        bridge = load_session_bridge_text()
        if bridge:
            base_ctx = f"{base_ctx}\n\n{bridge}" if base_ctx else bridge
    except Exception as e:
        logger.debug("session_context_bridge 跳过: %s", e)

    if extra_context:
        base_ctx = f"{base_ctx}\n\n{extra_context}" if base_ctx else extra_context

    # W26（对齐 IDE 思考-行动节奏）：引导“每步先思后行、一步一工具”——形成深度思考→行动的交替链
    _pace = ("\n\n[思考-行动节奏]\n执行任务时：每一步先简要推理（说明为什么做这一步），"
             "然后只调用一个工具；观察结果后再进入下一步，不要一次批量调用多个工具。")
    base_ctx = (base_ctx or "") + _pace

    try:
        prompt = engine.build_system_prompt(
            agent_id=agent_id,
            model_config_id=resolved_model_id,
            phase=phase,
            base_context=base_ctx,
        )
    except Exception as e:
        logger.warning("build_system_prompt 失败: %s", e)
        return None

    # 上岗证据（C3-②）：装配真正发生的点就是这里，故留痕下沉到本函数，
    # 覆盖 thinking_loop / build_sys_prompt_or_degraded / 任何直接调用方。
    # 旧实现接在上层 wrapper，而 daemon 走的是 thinking_loop → 直接调本函数，
    # 导致 role=daemon 恒为 0（有器官无神经的又一例）。
    # 只有产品角色（daemon/serve）会落行；守卫/测试/CLI 一律不写。
    try:
        from siqqis_core.rules import assembly_health

        assembly_health.loaded_once(agent_id)
    except Exception as e:  # noqa: BLE001
        logger.debug("[prompt] 装载留痕写入失败（不影响装配）: %s", e)
    return prompt


def build_sys_prompt_or_degraded(
    agent_id: str,
    *,
    model_id: str = "",
    phase: str = "exec",
    task_hint: str = "",
    trace_id: str = "",
    channel: str = "ask",
    fallback_base: str = "",
) -> str:
    """唯一的 system prompt 入口：主链失败时**声明式降级**，绝不再走第二隐式链。

    背景（W4）：旧实现里 ask 通道在 prompt_builder 异常时就静默改用
    ``base_sys + console_persona`` 手工拼一份，治理问答通道干脆从不走主链。
    后果：主链坏了系统仍“正常”回复，B6 这类身份/权限错配永远不显形。

    降级不等于兜底：返回体里带 ``[装配降级:...]`` 标记、落 assembly_health 事实、
    logger.error 点名，并明确告知模型“本次缺少领域知识与权限边界”，
    避免它在无约束下假充全知。
    """
    prompt = None
    err = ""
    try:
        prompt = build_unified_prompt(
            agent_id=agent_id,
            model_id=model_id or "sub_brain",
            phase=phase,
            task_hint=task_hint,
            trace_id=trace_id,
        )
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        logger.error("[prompt] 主链异常 channel=%s agent=%s: %s", channel, agent_id, err)

    if prompt:
        return prompt

    err = err or "prompt_builder 返回空（rule_engine/context_711 不可用）"
    try:
        from siqqis_core.rules import assembly_health

        assembly_health.record(
            agent_id or "unknown",
            "B6-x_prompt_builder_failed",
            detail=f"channel={channel} 主链装配失败，已声明式降级: {err}",
        )
        marker = assembly_health.marker("B6-x_prompt_builder_failed", agent_id or "unknown", channel=channel)
    except Exception:
        marker = f"[装配降级:B6-x_prompt_builder_failed agent={agent_id or 'unknown'} channel={channel}]"

    persona = ""
    try:
        persona = str((AGENT_REGISTRY.get(agent_id) or {}).get("console_persona") or "")
    except Exception:
        pass

    degraded = "\n\n".join([p for p in [
        marker,
        "[装配不完整告警] 本次未能装载你的领域知识（SKILL）、权限边界与记忆总线。"
        "因此：不得声称已查阅代码/文档/图谱；涉及具体路径、行号、数据时要标注「本次未验证」；"
        "需要动手变更前先说依赖装不全，请大王确认是否修复链路后再走。",
        (fallback_base or ""),
        (f"[当前智能体身份·降级版]\n{persona}" if persona else ""),
    ] if p])
    logger.error("[prompt] channel=%s agent=%s 已降级装配（主链未产出 prompt）", channel, agent_id)
    return degraded
