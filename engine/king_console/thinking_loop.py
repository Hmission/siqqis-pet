"""
SIQQIS_CORE 原生思考循环 — 两阶段 ReAct 模式。

阶段一（侦察）：只读工具 → 分析问题 → 生成方案 → 等大王确认
阶段二（执行）：大王确认后 → 解锁写入工具 → 执行修改

大王说人话（vibe 编程），AI 理解意图、搜索代码、分析问题、
提出方案、等确认、再动手。711 人在回路全程保障。
"""
from __future__ import annotations

import json
import logging
import time
import concurrent.futures
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("king_console.thinking_loop")

BASE_DIR = Path(__file__).resolve().parent.parent


def _parse_router_json(raw: str) -> Dict[str, Any]:
    """解析 agent_router 输出，容忍前置日志行。

    某些场景下子进程会在 JSON 前打印一行日志（例如 gateway 初始化日志）。
    这里优先解析完整文本，失败后退化为“从末行回溯 JSON”与“花括号截取”。
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("empty router output")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in reversed(lines):
        if not line.startswith("{"):
            continue
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidate = text[start : end + 1]
        return json.loads(candidate)

    raise ValueError("router output does not contain valid JSON")

try:
    from siqqis_core.rules.rule_engine import get_rule_engine as _get_rule_engine
    _RULE_ENGINE_AVAILABLE = True
except ImportError:
    _RULE_ENGINE_AVAILABLE = False

MAX_ITERATIONS = 15
MAX_TOOL_CALLS_PER_TURN = 5
ROUTER_GATE_TIMEOUT_SECONDS = 20
ROUTER_ROUTE_TIMEOUT_SECONDS = 30
MODEL_HTTP_TIMEOUT_SECONDS = 60
MODEL_TOTAL_TIMEOUT_SECONDS = 70

# 只读工具（侦察阶段可用）
READONLY_TOOLS = {
    "read_file", "list_dir", "grep_search", "glob_find",
    "git_ops",  # status/diff/log 是只读的
    "run_governance_check", "read_agent_skill",
    "query_knowledge_base", "query_knowledge_graph",
    "search_doc_index", "agent_router_gate_snapshot",
}

# 写入工具（确认后才解锁）
WRITE_TOOLS = {
    "write_file", "edit_file", "shell_exec",
}

VERIFY_EXTENSIONS = {".py", ".js", ".ts", ".tsx", ".jsx"}

# ── 智能模型路由（免费优先·按需升级） ──────────────────
# 本地免费模型（优先使用）
_LOCAL_MODELS = {
    "recon":  "sub_brain",             # 副脑 — 分析能力强，侦察首选
    "coding": "sub_brain",             # QwenNext 小脑 — 编码专精
    "fast":   "sub_brain",             # QwenNext 小脑 — 速答、简单任务
    "heavy":  "sub_brain",              # 副脑 — 复杂推理
}
# API 付费模型（本地不够时升级）
_API_MODELS = {
    "deepseek": "dashscope_1789791881836",   # W24（大王令）：DeepSeek V4.1-Flash @百炼（api-config 新条目——key 已修正为现网可用百炼 key，试打 200）
    "doubao2":  "doubao_1771347312056",            # 豆包 Seed-2.0
    "gemini":   "gemini_enterprise_1770432829663",  # Gemini 2.5 Flash
}

THINKING_MODEL_ROUTING: Dict[str, List[str]] = {
    "recon":   [_API_MODELS["deepseek"], _LOCAL_MODELS["recon"], _LOCAL_MODELS["fast"]],
    "coding":  [_API_MODELS["deepseek"], _LOCAL_MODELS["coding"], _LOCAL_MODELS["recon"], _API_MODELS["doubao2"]],
    "debug":   [_API_MODELS["deepseek"], _LOCAL_MODELS["recon"], _API_MODELS["doubao2"]],
    "git":     [_API_MODELS["deepseek"], _LOCAL_MODELS["fast"]],
    "docs":    [_API_MODELS["deepseek"], _LOCAL_MODELS["fast"]],
    "general": [_API_MODELS["deepseek"], _LOCAL_MODELS["recon"], _LOCAL_MODELS["fast"]],
}


class ThinkingLoop:
    """两阶段 ReAct 思考循环。

    阶段一（recon=True，默认）:
        大王说"视频太慢了" → AI 用只读工具搜索、分析 → 输出方案等确认
    阶段二（recon=False，大王确认后）:
        解锁写入工具 → 执行修改 → 汇报结果

    智能模型路由：侦察、编码、速答均优先用 QwenNext 副脑/小脑，
    复杂任务按需升级 API 模型。
    """

    # 智能体关键词 → agent_id（从 agent_router 的 routing_table 提取）
    _AGENT_KEYWORDS: Dict[str, List[str]] = {
        "liu-yi-fei":     [],
        "hu-mei-ren":     ["UI", "CSS", "样式", "动效", "美化", "布局", "主题"],
        "hei-xiong-jing": ["API", "后端", "service", "接口", "端点", "server", "数据库"],
        "qing-she-ya-tou": ["流水线", "pipeline", "引擎", "执行器", "编排", "调度", "画布", "节点", "引脚", "连线", "pin", "handle", "canvas", "wiring", "存储", "节点注册", "register"],
        "hong-yan":       ["规划", "计划", "拆解", "多步任务", "下一步", "plan"],
        "zhuo-mu-niao":   ["debug", "测试", "bug", "排错", "报错", "修复", "错误", "崩溃"],
        "lao-gui":        ["文档", "INDEX", "知识管理", "归档", "README", "收件箱"],
        "ye-xiao":        ["治理", "git治理", "收尾", "提交git", "提交代码", "合并分支", "清理分支", "merge", "push", "分支", "部署", "规则"],
        "chuan-shan-jia": [],
        "nv-yao":         ["闲聊", "分析", "评估", "架构分析"],
        "di-ting":        ["质检", "审计", "质量", "复盘", "四引领审计", "偏差审计", "路由审计", "合规审计"],
        "xie-zhi":        ["巡检", "合规", "治理检查", "督查", "四引领", "政治引领", "思想引领", "组织引领", "作风引领"],
    }

    _AGENT_NAMES: Dict[str, str] = {
        "liu-yi-fei": "蛛四妹", "hu-mei-ren": "狐美人",
        "hei-xiong-jing": "黑熊精", "qing-she-ya-tou": "青蛇丫头",
        "hong-yan": "鸿雁", "zhuo-mu-niao": "啄木鸟",
        "lao-gui": "老龟", "ye-xiao": "夜枭",
        "chuan-shan-jia": "穿山甲", "nv-yao": "女妖",
        "di-ting": "谛听", "xie-zhi": "獬豸",
    }

    _AGENT_SELF: Dict[str, str] = {
        "liu-yi-fei": "四妹", "hu-mei-ren": "美人",
        "hei-xiong-jing": "俺老熊", "qing-she-ya-tou": "丫头",
        "hong-yan": "雁某", "zhuo-mu-niao": "本鸟",
        "lao-gui": "老朽", "ye-xiao": "夜枭",
        "chuan-shan-jia": "小甲", "nv-yao": "奴家",
        "di-ting": "谛听", "xie-zhi": "獬豸",
    }

    # 智能体 → 适合的任务类型（用于模型路由）
    _AGENT_TASK_TYPE: Dict[str, str] = {
        "liu-yi-fei": "idle", "hu-mei-ren": "coding", "hei-xiong-jing": "coding",
        "qing-she-ya-tou": "coding", "hong-yan": "general", "zhuo-mu-niao": "debug",
        "lao-gui": "docs", "ye-xiao": "general", "chuan-shan-jia": "idle",
        "nv-yao": "general", "di-ting": "general", "xie-zhi": "general",
    }

    def __init__(
        self,
        config_id: str = "",
        model_override: str = "",
        agent_id: str = "",
        task_type: str = "",
        recon_only: bool = True,
        session_id: str = "",
        seed_trace_id: str = "",
    ):
        self.config_id = config_id
        self.model_override = model_override
        self.agent_id = agent_id
        self.task_type = task_type
        self.recon_only = recon_only
        self.session_id = session_id
        self._resolved_model_id = ""
        self._resolved_provider_id = ""
        self._total_usage: Dict[str, int] = {
            "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "calls": 0,
        }
        try:
            self._rule_engine = _get_rule_engine() if _RULE_ENGINE_AVAILABLE else None
        except Exception as e:
            logger.warning("规则引擎初始化失败（不阻塞）: %s", e)
            self._rule_engine = None

        self._messages: List[Dict[str, Any]] = []
        self._iteration = 0
        self._tool_calls_total = 0
        self._start_time = 0.0

        self._gateway = None
        self._tools_dispatch = None
        self._tool_defs = None
        self._tool_defs_full = None
        self._context_mgr = None
        self._router_session_id = (session_id or "default").strip() or "default"
        self.seed_trace_id = (seed_trace_id or "").strip()
        self._router_trace_id = ""
        self._router_activation_id = ""
        self._router_bridge_context: Dict[str, Any] = {}
        self._model_gateway_fallback_used = False

    def _match_agent(self, user_message: str) -> str:
        """从大王的自然语言中匹配最相关的智能体。

        大王不说"路由到黑熊精"，而是说"接口报500了"——
        我们通过关键词匹配找到 hei-xiong-jing。
        """
        if self.agent_id:
            return self.agent_id

        msg_lower = user_message.lower()

        # 治理优先快路由（零模型额外token）：Git治理→夜枭；四引领/合规巡检→獬豸。
        governance_words = ("治理", "git治理", "治理收尾", "收尾")
        git_words = ("git", "分支", "merge", "push", "提交", "合并", "清理")
        audit_words = ("四引领", "巡检", "督查", "合规审计", "政治引领", "思想引领", "组织引领", "作风引领")
        if any(w in user_message for w in governance_words):
            if any(w in msg_lower for w in git_words):
                return "ye-xiao"
            if any(w in user_message for w in audit_words):
                return "xie-zhi"
            return "ye-xiao"

        best_id, best_score = "nv-yao", 0  # 默认兜底：女妖

        for agent_id, keywords in self._AGENT_KEYWORDS.items():
            score = sum(1 for kw in keywords if kw.lower() in msg_lower)
            if score > best_score:
                best_score = score
                best_id = agent_id

        logger.info("意图匹配: '%s...' → %s (score=%d)", user_message[:30], best_id, best_score)
        return best_id

    def _resolve_task_type(self) -> str:
        """根据智能体和阶段确定任务类型。"""
        if self.task_type:
            return self.task_type
        return self._AGENT_TASK_TYPE.get(self.agent_id, "general")

    def _select_model_config(self) -> str:
        """智能模型路由：根据阶段 + 任务类型选择最优模型。

        策略：侦察一律用 副脑（免费且强），
        执行按 task_type 选专精模型，本地优先、API 兜底。
        """
        def _canonical_config_id(raw: str) -> str:
            try:
                from services.model_router import resolve_config_id

                return resolve_config_id(raw) or raw
            except Exception:
                return raw

        if self.model_override:
            return _canonical_config_id(self.model_override)

        if self.config_id:
            try:
                from king_agent_daemon import _resolve_api_gateway_config
                from king_console.chat_engine import _read_json, CONFIG_FILE
                cfg = _read_json(CONFIG_FILE) or {}
                resolved_config_id = _canonical_config_id(self.config_id)
                gw = _resolve_api_gateway_config(cfg, override_config_id=resolved_config_id)
                if gw and gw.get("endpoint"):
                    self._resolved_model_id = resolved_config_id
                    self._resolved_provider_id = str(gw.get("provider_id", "") or "")
                    logger.info(
                        "模型路由: 显式指定 config_id=%s (%s)",
                        resolved_config_id,
                        gw.get("model", "?"),
                    )
                    return resolved_config_id
            except Exception as e:
                logger.warning("显式模型 %s 不可用: %s", self.config_id, e)

        if self.recon_only:
            chain = THINKING_MODEL_ROUTING.get("recon", [_LOCAL_MODELS["recon"]])
        else:
            task = self._resolve_task_type()
            chain = THINKING_MODEL_ROUTING.get(task, THINKING_MODEL_ROUTING["general"])

        # 尝试降级链：逐个验证模型可用性
        for config_id in chain:
            try:
                from king_agent_daemon import _resolve_api_gateway_config
                from king_console.chat_engine import _read_json, CONFIG_FILE
                cfg = _read_json(CONFIG_FILE) or {}
                resolved_config_id = _canonical_config_id(config_id)
                gw = _resolve_api_gateway_config(cfg, override_config_id=resolved_config_id)
                if gw and gw.get("endpoint"):
                    self._resolved_model_id = resolved_config_id
                    self._resolved_provider_id = str(gw.get("provider_id", "") or "")
                    logger.info(
                        "模型路由: phase=%s task=%s → %s (%s)",
                        "recon" if self.recon_only else "exec",
                        self._resolve_task_type(), resolved_config_id, gw.get("model", "?"),
                    )
                    return resolved_config_id
                else:
                    logger.warning("模型 %s 解析为空 (gw=%s)", resolved_config_id, gw)
            except Exception as e:
                logger.warning("模型 %s 不可用: %s", config_id, e)
                continue

        logger.warning("所有模型路由失败，使用默认配置")
        return ""

    def _ensure_deps(self):
        """延迟加载依赖。"""
        if self._gateway is None:
            try:
                from scripts.model.model_gateway import ModelGateway
                self._gateway = ModelGateway()
            except ImportError:
                logger.warning("ModelGateway 不可用，尝试直接调用 API")
                self._gateway = None

        if self._tools_dispatch is None:
            from king_console.tools import dispatch_tool, TOOL_DEFS
            self._tools_dispatch = dispatch_tool
            self._tool_defs_full = TOOL_DEFS
            if self.recon_only:
                self._tool_defs = [
                    t for t in TOOL_DEFS
                    if t.get("function", {}).get("name", "") not in WRITE_TOOLS
                ]
            else:
                self._tool_defs = TOOL_DEFS

        if self._context_mgr is None:
            from king_console.context_711 import Context711Manager
            self._context_mgr = Context711Manager()

    def run(
        self,
        user_message: str,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        system_prompt_extra: str = "",
    ) -> Dict[str, Any]:
        """执行一次完整的思考循环。

        Args:
            user_message: 大王的指令
            on_event: 流式事件回调 {"type": "thinking"|"tool_call"|"tool_result"|"response", ...}
            system_prompt_extra: 额外的系统提示词

        Returns:
            {"ok": True, "response": "最终回复", "tool_calls": N, "iterations": N, "duration_ms": N}
        """
        self._ensure_deps()
        self._start_time = time.time()
        self._iteration = 0
        self._tool_calls_total = 0
        # W16：产物清单（write_file 落盘路径——随结果结转）
        self._artifacts: List[str] = []
        self._model_gateway_fallback_used = False

        emit = on_event or (lambda e: None)

        # ── Phase 3: 程序化门禁 ──
        gate_info = self._governance_gate()
        if gate_info:
            # W12：治理分诚实取源（perception→brief 兜底；取不到就不带 score——禁裸 '?分'）
            _per = gate_info.get("perception")
            _per = _per if isinstance(_per, dict) else {}
            gov_score = _per.get("governance_score")
            if gov_score is None:
                _brief = gate_info.get("brief")
                gov_score = (_brief or {}).get("governance_score") if isinstance(_brief, dict) else None
            _gate_payload = {"type": "governance", "event": "gate",
                             "gate": gate_info.get("gate", "unknown"),
                             "execution_guard": self._extract_execution_guard(gate_info)}
            if gov_score is not None:
                _gate_payload["score"] = gov_score
            emit(_gate_payload)
            guard = self._extract_execution_guard(gate_info)
            if guard and guard.get("allow_route") is False:
                return self._fail_closed(
                    emit,
                    self._build_gate_block_message(
                        gate_info,
                        fallback="当前门禁未放行 route，已阻断本轮。",
                    ),
                    event="gate_blocked",
                )

        # 智能体意图匹配（大王说人话 → 自动识别领域）
        if not self.agent_id:
            self.agent_id = self._match_agent(user_message)
        if not self.task_type:
            self.task_type = self._resolve_task_type()

        # 智能模型路由（免费优先·按需升级）
        selected_config = self._select_model_config()
        if selected_config:
            self.config_id = selected_config

        # 多轮续聊 / 执行确认：沿用前端或 pending 传入的 trace，8099 D5 与 Cursor 对齐
        if self.seed_trace_id:
            self._router_trace_id = self.seed_trace_id

        # ── Phase 3: 自动路由智能体 ──
        route_result = self._auto_route(emit)
        if not self._route_has_activation(route_result):
            return self._fail_closed(
                emit,
                self._build_route_block_message(route_result),
                event="route_blocked",
            )

        if not self.recon_only:
            gate_recheck = self._governance_gate()
            if gate_recheck:
                emit({
                    "type": "governance",
                    "event": "gate_recheck",
                    "gate": gate_recheck.get("gate", "unknown"),
                    "execution_guard": self._extract_execution_guard(gate_recheck),
                    "activation_id": self._router_activation_id,
                })
                post_guard = self._extract_execution_guard(gate_recheck)
                if post_guard and post_guard.get("allow_execute") is False:
                    return self._fail_closed(
                        emit,
                        self._build_gate_block_message(
                            gate_recheck,
                            fallback="route 已建立，但执行门禁仍未放行，已阻断本轮。",
                        ),
                        event="execution_blocked",
                    )

        emit({
            "type": "routing",
            "agent_id": self.agent_id,
            "agent_name": self._AGENT_NAMES.get(self.agent_id, self.agent_id),
            "agent_self": self._AGENT_SELF.get(self.agent_id, ""),
            "task_type": self.task_type,
            "model_config": self._resolved_model_id,
            "phase": "recon" if self.recon_only else "exec",
            "display_text": f"大王，{self._AGENT_SELF.get(self.agent_id, '本专工')}在岗。",
        })

        # 构建系统提示词
        system_prompt = self._build_system_prompt(user_message, system_prompt_extra)

        try:
            from king_console.evidence_prefetch import build_evidence_prefetch_block

            prefetch = build_evidence_prefetch_block(user_message, recon_only=self.recon_only)
            if prefetch:
                system_prompt = system_prompt + "\n\n[预取证据]\n" + prefetch
        except Exception as e:
            logger.warning("evidence_prefetch 跳过: %s", e)

        # 初始化消息历史
        self._messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ]

        emit({
            "type": "thinking",
            "message": "正在分析任务...",
            "agent_id": self.agent_id or "",
            "agent_name": self._AGENT_NAMES.get(self.agent_id, self.agent_id),
        })

        # GAP-03: 执行阶段前创建检查点
        self._has_checkpoint = False
        if not self.recon_only:
            self._create_checkpoint(emit)

        # ReAct 循环
        while self._iteration < MAX_ITERATIONS:
            self._iteration += 1

            # 调用模型
            model_response = self._call_model_with_timeout()
            if model_response is None:
                # W28（对齐 W16 到限哲学）：模型超时=阶段性收口（非“执行出错”）——
                # 深度思考模型（reasoning）+长上下文场景下，超时属于可续跑状态而非任务失败；
                # 保留已完成工作，前端「▶ 继续」可续（需 8099 重启生效）。
                result = self._error_result(f"模型响应超时（>{MODEL_HTTP_TIMEOUT_SECONDS}s）")
                result["ok"] = True
                result["needs_continue"] = True
                result["response"] = (f"⏸ 模型响应超时（>{MODEL_HTTP_TIMEOUT_SECONDS}s，本轮已做的工作已保留）。点「▶ 继续」接着跑，或稍后重发。")
                self._write_chain_log(result)
                emit({
                    "type": "error",
                    "error": result.get("response", "模型调用失败"),
                    "agent_id": self.agent_id or "",
                    "agent_name": self._AGENT_NAMES.get(self.agent_id, self.agent_id),
                })
                self._write_chain_log(result)
                # W21：所有已 route 的路径统一归港（含 recon——recon 已 route 记在岗，不归还会自阻断下一次聊天）
                self._auto_return("failed", emit)
                return result

            # Phase 3: 成本追踪
            self._track_usage(model_response)

            # 解析响应
            content = model_response.get("content", "")
            tool_calls = model_response.get("tool_calls", [])

            # W26（对齐 IDE：“深度思考→行动”交替链）：每轮先 emit 深度思考（reasoning+时长），
            # 再执行工具；无工具终答路径也同样先发思考——思考与行动在时间线上自然交替。
            _reasoning = str(model_response.get("reasoning") or "").strip()
            if _reasoning:
                emit({
                    "type": "thinking",
                    "kind": "reasoning",
                    "message": _reasoning,
                    "duration_ms": int(model_response.get("reasoning_ms") or 0),
                    "agent_id": self.agent_id or "",
                    "agent_name": self._AGENT_NAMES.get(self.agent_id, self.agent_id),
                    "agent_self": self._AGENT_SELF.get(self.agent_id, ""),
                })

            # 无工具调用 → 最终回复
            if not tool_calls:
                if self.recon_only and self._model_gateway_fallback_used:
                    warn = True
                    try:
                        from king_console.chat_engine import CONFIG_FILE, _read_json

                        lp = (_read_json(CONFIG_FILE) or {}).get("llm_params") or {}
                        if lp.get("warn_on_gateway_fallback") is False:
                            warn = False
                    except Exception:
                        pass
                    if warn and content:
                        prefix = (
                            "[提示] 本轮模型经无工具网关降级，回答未经过仓库工具链验证，请核对文档或到 Cursor 查证。\n\n"
                        )
                        if not content.startswith(prefix):
                            content = prefix + content
                # Phase 4: 偏离检测
                if self._rule_engine and self.agent_id:
                    deviations = self._rule_engine.check_response_deviation(
                        self.agent_id, content,
                    )
                    if deviations:
                        emit({"type": "governance", "event": "deviation",
                              "count": len(deviations), "details": deviations})

                emit({
                    "type": "response",
                    "content": content,
                    "agent_id": self.agent_id or "",
                    "agent_name": self._AGENT_NAMES.get(self.agent_id, self.agent_id),
                    "agent_self": self._AGENT_SELF.get(self.agent_id, ""),
                    "model": model_response.get("model", "") or "",
                    "model_config": self._resolved_model_id or "",
                })
                result = self._success_result(content, model_response.get("model", "") or "")
                # Phase 3: 链路日志 + 自动回归
                self._write_chain_log(result)
                if not self.recon_only:
                    self._discard_checkpoint()
                # W21：recon 完成也归港——recon 已 route 记在岗；“king-chat”格场景实锤：不归还会 30 分钟内自阻断下一次聊天
                self._auto_return("success", emit)
                return result

            # 有工具调用 → 执行
            if content:
                emit({
                    "type": "thinking",
                    "message": content,
                    "agent_id": self.agent_id or "",
                    "agent_name": self._AGENT_NAMES.get(self.agent_id, self.agent_id),
                    "agent_self": self._AGENT_SELF.get(self.agent_id, ""),
                })

            # 记录 assistant 消息（含 tool_calls）
            assistant_msg: Dict[str, Any] = {"role": "assistant"}
            if content:
                assistant_msg["content"] = content
            assistant_msg["tool_calls"] = [
                {
                    "id": tc.get("id", f"call_{self._tool_calls_total + i}"),
                    "type": "function",
                    "function": {
                        "name": tc.get("function", {}).get("name", ""),
                        "arguments": tc.get("function", {}).get("arguments", "{}"),
                    },
                }
                for i, tc in enumerate(tool_calls[:MAX_TOOL_CALLS_PER_TURN])
            ]
            self._messages.append(assistant_msg)

            # 执行每个工具调用
            for tc in tool_calls[:MAX_TOOL_CALLS_PER_TURN]:
                func = tc.get("function", {})
                tool_name = func.get("name", "unknown")
                try:
                    args_str = func.get("arguments", "{}")
                    if isinstance(args_str, str):
                        args = json.loads(args_str)
                    else:
                        args = args_str
                except json.JSONDecodeError:
                    args = {}

                emit({"type": "tool_call", "tool": tool_name, "args": args})

                # W16：产物收集（write_file 落盘路径随结果结转，回执可见）
                if tool_name == "write_file" and isinstance(args, dict):
                    _ap = str(args.get("path") or args.get("file_path") or "").strip()
                    if _ap and _ap not in self._artifacts:
                        self._artifacts.append(_ap)

                # Phase 4: 规则引擎权限检查
                if self._rule_engine and self.agent_id:
                    file_path = args.get("path", args.get("file_path", ""))
                    allowed, reason = self._rule_engine.check_tool_permission(
                        agent_id=self.agent_id,
                        tool_name=tool_name,
                        file_path=file_path,
                        phase="recon" if self.recon_only else "exec",
                        has_confirmation=not self.recon_only,
                    )
                    if not allowed:
                        result_str = json.dumps(
                            {"ok": False, "error": f"规则引擎拦截: {reason}"},
                            ensure_ascii=False,
                        )
                        emit({"type": "tool_result", "tool": tool_name,
                              "ok": False, "preview": reason})
                        tool_msg = {
                            "role": "tool",
                            "tool_call_id": tc.get("id", f"call_{self._tool_calls_total}"),
                            "content": result_str,
                        }
                        self._messages.append(tool_msg)
                        self._tool_calls_total += 1
                        continue

                # 执行工具
                result_str = self._tools_dispatch(tool_name, args)
                self._tool_calls_total += 1

                # 解析结果用于事件
                try:
                    result_obj = json.loads(result_str)
                    ok = result_obj.get("ok", False)
                except json.JSONDecodeError:
                    result_obj = {"raw": result_str}
                    ok = True

                emit({"type": "tool_result", "tool": tool_name, "ok": ok,
                      "preview": result_str[:200]})

                # GAP-10: 写入工具执行后自动验证
                if ok and tool_name in ("write_file", "edit_file"):
                    changed_path = args.get("path", args.get("file_path", ""))
                    if changed_path:
                        vr = self._verify_change(changed_path, emit)
                        if not vr.get("ok") and not vr.get("skipped"):
                            logger.warning("自验证失败: %s → %s", changed_path, vr.get("errors"))
                            if self._has_checkpoint:
                                self._rollback_checkpoint(emit)
                                rollback_msg = f"验证失败，已自动回滚: {vr['errors'][0]['error'][:100]}"
                                result = self._error_result(rollback_msg)
                                self._write_chain_log(result)
                                self._auto_return("failed", emit)
                                return result

                # 添加 tool 结果到消息历史
                tool_msg = {
                    "role": "tool",
                    "tool_call_id": tc.get("id", f"call_{self._tool_calls_total}"),
                    "content": result_str,
                }
                self._messages.append(tool_msg)

        # W16（契约 §三）：到限=阶段性收口——保留已完成工作与 checkpoint（不回滚），前端“▶ 继续”续跑
        result = self._error_result(f"达到本轮最大迭代次数 ({MAX_ITERATIONS})")
        result["ok"] = True
        result["needs_continue"] = True
        result["response"] = (
            f"⏸ 本轮已达阶段上限（{MAX_ITERATIONS} 轮 / 工具 {self._tool_calls_total} 次），"
            "已完成的工作已保留。点「▶ 继续」接着跑。"
        )
        self._write_chain_log(result)
        # W21：所有已 route 的路径统一归港（含 recon——防自阻断）
        self._auto_return("partial", emit)
        return result

    def _build_system_prompt(self, user_message: str, extra: str, intent_id: str = "") -> str:
        """构建系统提示词。优先走统一 prompt_builder，回退内置指导。"""
        phase = "recon" if self.recon_only else "exec"

        try:
            from king_console.prompt_builder import build_unified_prompt
            unified = build_unified_prompt(
                agent_id=self.agent_id,
                model_id=self._resolved_model_id or "sub_brain",
                phase=phase,
                task_hint=user_message,
                extra_context=extra or "",
                trace_id=self._router_trace_id or "",
                intent_id=intent_id,
            )
            if unified:
                return unified
        except Exception:
            pass

        parts = []
        if self._context_mgr:
            ctx = self._context_mgr.build_system_context(
                agent_id=self.agent_id,
                task_hint=user_message,
                model_config=self._resolved_model_id,
                phase=phase,
                trace_id=self._router_trace_id or "",
                intent_id=intent_id,
            )
            if ctx:
                parts.append(ctx)

        if self._rule_engine and self.agent_id:
            rule_prompt = self._rule_engine.build_system_prompt(
                agent_id=self.agent_id,
                model_config_id=self._resolved_model_id or "sub_brain",
                phase=phase,
                base_context="\n\n".join(parts),
            )
            parts = [rule_prompt]
        else:
            if self.recon_only:
                parts.append(self._recon_instructions())
            else:
                parts.append(self._exec_instructions())

        if extra:
            parts.append(extra)

        return "\n\n".join(parts)

    def _recon_instructions(self) -> str:
        """阶段一：侦察分析指导。大王说人话，AI 理解并分析。"""
        return (
            "【当前阶段：侦察分析】\n"
            "大王用自然语言描述了一个需求或问题。你的任务：\n"
            "1. 理解大王的意图（大王不是程序员，会说人话而非技术术语）\n"
            "2. 用搜索和读取工具找到相关代码和文件\n"
            "3. 分析问题根因或需求实现方案\n"
            "4. 输出一份简明方案给大王审批\n\n"
            "可用工具：read_file / list_dir / search_doc_index / grep_search / glob_find / git_ops / "
            "run_governance_check / agent_router_gate_snapshot / query_knowledge_base / query_knowledge_graph\n"
            "（当前阶段不能修改文件，等大王确认后才执行）\n\n"
            "输出格式（必须）：\n"
            "> 一句话口述：我发现了什么问题 / 我打算怎么做\n\n"
            "## 分析\n简明说清楚现状（面向决策者，不贴代码）\n\n"
            "## 方案\n用有序列表说明要做什么改动，每条说清目的和风险\n\n"
            "## 风险评估\n改动影响范围、可能出问题的地方\n\n"
            "## 请大王定夺\n一句话请示：是否执行？\n\n"
            "铁律：用中文回复。面向决策者，不贴代码片段。"
        )

    def _exec_instructions(self) -> str:
        """阶段二：执行修改指导。大王已确认，开始动手。"""
        return (
            "【当前阶段：确认执行】\n"
            "大王已确认方案，现在执行修改。\n\n"
            "可用工具：read_file / write_file / edit_file / grep_search / glob_find / "
            "shell_exec / git_ops / 全部工具\n\n"
            "执行规则：\n"
            "1. 先 read_file 确认当前内容，再 edit_file 精确替换\n"
            "2. edit_file 的 old_string 必须完全匹配（含缩进空白）\n"
            "3. 每个修改后简要说明改了什么\n"
            "4. 完成后汇报：改了哪些文件、怎样验证、有什么风险\n\n"
            "用中文回复大王。"
        )

    def _call_model(self) -> Optional[Dict[str, Any]]:
        """调用模型，支持 tool_use。"""
        if self.config_id and self._resolved_provider_id in ("gemini", "gemini_enterprise"):
            try:
                return self._call_via_api_gateway()
            except Exception as e:
                logger.error("API Gateway 原生模型调用失败: %s", e)
        # 优先尝试直接 HTTP 调用（支持 tool_use）
        try:
            return self._call_via_http()
        except Exception as e:
            logger.error("HTTP 模型调用失败: %s", e)
            if "timed out" in str(e).lower() or "timeout" in type(e).__name__.lower():
                return None
            # 降级到 model_gateway（可能不支持 tool_use）
            try:
                return self._call_via_gateway()
            except Exception as e2:
                logger.error("Gateway 模型调用也失败: %s", e2)
                return None

    def _call_model_with_timeout(self) -> Optional[Dict[str, Any]]:
        """给整次模型调用加总截止线，避免 SSE 连接一直悬挂。"""
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        future = executor.submit(self._call_model)
        try:
            return future.result(timeout=MODEL_TOTAL_TIMEOUT_SECONDS)
        except concurrent.futures.TimeoutError:
            logger.error("模型总调用超过 %s 秒，终止等待", MODEL_TOTAL_TIMEOUT_SECONDS)
            future.cancel()
            return None
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

    def _call_via_api_gateway(self) -> Dict[str, Any]:
        """通过 API Gateway 原生适配器调用指定配置。"""
        import asyncio

        try:
            from api_gateway.adapters import get_adapter_registry
            from api_gateway.adapters.llm.gemini import GeminiAdapter
            from api_gateway.gateway import APIGateway
            from api_gateway.models.enums import ServiceType
            from api_gateway.models.request import APIRequest
        except ImportError as _e:
            raise RuntimeError(
                "api_gateway not available in public release · "
                "King Console 8099 gateway path requires a local api_gateway · "
                "请在本地配置模型服务后使用 · ADR-0016 W2 · "
                f"import error: {_e}"
            ) from _e

        if self._resolved_provider_id in ("gemini", "gemini_enterprise"):
            try:
                get_adapter_registry().register_class(GeminiAdapter)
            except Exception:
                pass

        payload = {
            "messages": list(self._messages),
            "temperature": 0.3,
            "max_tokens": 4096,
        }
        if self.model_override:
            payload["model"] = self.model_override

        request = APIRequest(
            service_type=ServiceType.LLM,
            provider_id=self._resolved_provider_id,
            config_id=self.config_id,
            payload=payload,
        )

        def _run_gateway():
            return asyncio.run(APIGateway().execute(request))

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                response = pool.submit(_run_gateway).result(timeout=180)
        else:
            response = _run_gateway()

        if not response or not response.is_success:
            error = getattr(response, "error", None)
            raise RuntimeError(getattr(error, "message", "") or "gateway execute failed")

        result = response.result or {}
        return {
            "content": result.get("content", "") or "",
            "tool_calls": result.get("tool_calls", []) or [],
            "model": result.get("model", self.model_override or self._resolved_model_id or ""),
            "usage": result.get("usage", {}) or {},
        }

    def _call_via_http(self) -> Dict[str, Any]:
        """通过 HTTP 直接调用 OpenAI 兼容 API（支持 function calling）。

        优先使用智能路由选出的 config_id，降级到 chat_engine 默认配置。
        """
        import urllib.request
        import urllib.error

        endpoint, model, api_key = "", "", ""

        # 优先：智能路由选出的 config_id
        if self.config_id:
            try:
                from king_agent_daemon import _resolve_api_gateway_config
                from king_console.chat_engine import _read_json
                cfg = _read_json(str(BASE_DIR / "config" / "king_config.json")) or {}
                gw = _resolve_api_gateway_config(cfg, override_config_id=self.config_id)
                if gw:
                    endpoint = gw["endpoint"]
                    if not endpoint.endswith("/chat/completions"):
                        endpoint = endpoint.rstrip("/")
                        # 豆包 /api/v3/responses 不能拼 /v1/chat/completions，会 404
                        if "/responses" in endpoint:
                            endpoint = endpoint.split("/responses")[0].rstrip("/") + "/chat/completions"
                        else:
                            endpoint = endpoint + "/v1/chat/completions"
                    model = gw["model"]
                    api_key = gw.get("api_key") or "local"
            except Exception as e:
                logger.warning("智能路由配置解析失败 (%s): %s", self.config_id, e)

        # 降级：chat_engine 默认
        if not endpoint:
            from king_console.chat_engine import resolve_model_config
            config = resolve_model_config()
            endpoint = config["endpoint"]
            model = config["model"]
            api_key = config["api_key"]

        if self.model_override:
            model = self.model_override

        body = {
            "model": model,
            "messages": self._messages,
            "tools": self._tool_defs,
            "temperature": 0.3,
            "max_tokens": 4096,
        }

        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )

        _t0 = time.time()
        with urllib.request.urlopen(req, timeout=MODEL_HTTP_TIMEOUT_SECONDS) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        _model_ms = int((time.time() - _t0) * 1000)

        choice = data.get("choices", [{}])[0]
        message = choice.get("message", {})
        # W26（对齐 IDE 深度思考形态）：捕获 reasoning_content 与模型耗时——
        # deepseek-v4.1 系列原生吐思考（实测 168+ 字/次），引擎不捕即丢
        reasoning = message.get("reasoning_content") or message.get("reasoning") or ""

        return {
            "content": message.get("content", ""),
            "reasoning": str(reasoning),
            "reasoning_ms": _model_ms,
            "tool_calls": message.get("tool_calls", []),
            "model": data.get("model", model),
            "usage": data.get("usage", {}),
        }

    def _call_via_gateway(self) -> Dict[str, Any]:
        """通过 model_gateway 调用（降级，不支持 tool_use）。"""
        if not self._gateway:
            raise RuntimeError("ModelGateway 不可用")

        prompt = ""
        for msg in self._messages:
            if msg["role"] == "user":
                prompt = msg.get("content", "")

        system = ""
        for msg in self._messages:
            if msg["role"] == "system":
                system = msg.get("content", "")
                break

        result = self._gateway.chat(
            prompt=prompt,
            system_prompt=system,
            task_type=self.task_type,
            config_id=self.config_id or None,
        )

        if result.get("ok"):
            self._model_gateway_fallback_used = True
            return {
                "content": result.get("content", ""),
                "tool_calls": [],
                "model": result.get("model", self.model_override or self._resolved_model_id or ""),
            }
        else:
            raise RuntimeError(result.get("error", "unknown"))

    def _success_result(self, response: str, model: str = "") -> Dict[str, Any]:
        elapsed = int((time.time() - self._start_time) * 1000)
        result = {
            "ok": True,
            "response": response,
            "tool_calls": self._tool_calls_total,
            "iterations": self._iteration,
            # W14（燃点自检）：本轮是否真正点火（工具被调用）——如实记录，防“静默一轮”复发无感
            "tool_fire": self._tool_calls_total > 0,
            "artifacts": list(self._artifacts),
            "duration_ms": elapsed,
            "phase": "recon" if self.recon_only else "exec",
            "routing": {
                "agent_id": self.agent_id,
                "agent_name": self._AGENT_NAMES.get(self.agent_id, self.agent_id),
                "agent_self": self._AGENT_SELF.get(self.agent_id, ""),
                "task_type": self.task_type,
                "model_config": self._resolved_model_id,
                "response_model": model or self.model_override or self._resolved_model_id,
                "trace_id": self._router_trace_id,
                "activation_id": self._router_activation_id,
                "session_id": self._router_session_id,
            },
            "usage": self._total_usage,
        }
        if self.recon_only:
            result["needs_confirmation"] = True
            result["confirm_hint"] = "大王确认后说「执行」「确认」「去做」即可开始修改"
        return result

    def _error_result(self, error: str) -> Dict[str, Any]:
        elapsed = int((time.time() - self._start_time) * 1000)
        return {
            "ok": False,
            "error": error,
            "response": f"执行出错: {error}",
            "tool_calls": self._tool_calls_total,
            "iterations": self._iteration,
            "tool_fire": self._tool_calls_total > 0,
            "artifacts": list(self._artifacts),
            "duration_ms": elapsed,
            "phase": "recon" if self.recon_only else "exec",
            "routing": {
                "agent_id": self.agent_id,
                "agent_name": self._AGENT_NAMES.get(self.agent_id, self.agent_id),
                "agent_self": self._AGENT_SELF.get(self.agent_id, ""),
                "task_type": self.task_type,
                "model_config": self._resolved_model_id,
                "trace_id": self._router_trace_id,
                "activation_id": self._router_activation_id,
                "session_id": self._router_session_id,
            },
            "usage": self._total_usage,
        }

    # ── Phase 3: 治理深度集成 ─────────────────────────────

    def _router_env(self) -> Dict[str, str]:
        """为 agent_router subprocess 注入稳定会话主权。

        W13：聊天链固定责任格 "king-chat"——不借用窗格/workspace 推断格，
        防“借到在岗窗被判 specialist_active 误拦”；该格内 route/return 自闭环，
        且每次 gate 走全流程=顺带执行 stale 清理（聊天链自我保洁）。
        """
        import os

        env = os.environ.copy()
        env["DWS_SESSION"] = "king-chat"
        return env

    def _router_call(self, args: List[str], timeout: int) -> Dict[str, Any]:
        """统一执行 agent_router 子进程，并绑定同一 DWS_SESSION。"""
        import subprocess

        cmd = ["python", "scripts/agent/agent_router.py", *args]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(BASE_DIR),
            env=self._router_env(), encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"router_exit_{proc.returncode}")
        return _parse_router_json(proc.stdout or "")

    def _governance_gate(self) -> Dict[str, Any]:
        """程序化门禁：调用 agent_router gate 检查当前治理状态。

        返回 gate 结果（governance_score、inbox、alerts 等）。
        这里只做事实采样；真正的阻断由 run() 在 route / exec 前闭环执行。
        """
        try:
            result = self._router_call(["gate"], timeout=ROUTER_GATE_TIMEOUT_SECONDS)
            if result.get("session_id"):
                self._router_session_id = str(result["session_id"])
            return result
        except Exception as e:
            logger.warning("门禁检查失败: %s", e)
        return {}

    def _extract_execution_guard(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        guard = payload.get("execution_guard")
        return guard if isinstance(guard, dict) else {}

    def _route_has_activation(self, route_result: Dict[str, Any]) -> bool:
        if not isinstance(route_result, dict):
            return False
        if not route_result.get("ok"):
            return False
        return bool(str(route_result.get("activation_id") or "").strip())

    def _build_gate_block_message(self, gate_info: Dict[str, Any], *, fallback: str) -> str:
        guard = self._extract_execution_guard(gate_info)
        hint = (
            guard.get("reason")
            or gate_info.get("hint")
            or gate_info.get("_display")
            or fallback
        )
        text = str(hint or fallback).strip()
        if "route" in text.lower() or "专工" in text:
            return text
        return f"{fallback} {text}".strip()

    def _build_route_block_message(self, route_result: Dict[str, Any]) -> str:
        if isinstance(route_result, dict):
            hint = (
                route_result.get("reason")
                or route_result.get("message")
                or route_result.get("_display")
                or ""
            )
            text = str(hint).strip()
            if text:
                return f"当前无真实专工在岗，route 未成功，已阻断本轮。{text}"
        return "当前无真实专工在岗，route 未成功，已阻断本轮。"

    def _fail_closed(self, emit: Callable, error: str, *, event: str) -> Dict[str, Any]:
        emit({
            "type": "governance",
            "event": event,
            "error": error,
            "agent_id": self.agent_id or "",
            "activation_id": self._router_activation_id,
            "phase": "recon" if self.recon_only else "exec",
        })
        result = self._error_result(error)
        # W13：门禁阻断是预期内治理行为，不是“执行出错”——回执文本统一为阻断陈述
        result["response"] = f"⛔ 本轮已被门禁阻断：{error}"
        self._write_chain_log(result)
        return result

    def _auto_route(self, emit: Callable) -> Dict[str, Any]:
        """基于意图匹配自动路由智能体（静默，大王无感）。

        在 thinking_loop 内部调用 agent_router route，
        让链路日志记录每次智能体路由。
        """
        if not self.agent_id:
            return {}
        try:
            route_result = self._router_call(["route", "--agent", self.agent_id], timeout=ROUTER_ROUTE_TIMEOUT_SECONDS)
            if route_result.get("session_id"):
                self._router_session_id = str(route_result["session_id"])
            self._router_trace_id = str(route_result.get("trace_id") or self._router_trace_id)
            self._router_activation_id = str(route_result.get("activation_id") or self._router_activation_id)
            self._update_router_bridge_context(route_result)
            if self._route_has_activation(route_result):
                emit({
                    "type": "governance",
                    "event": "route",
                    "agent_id": self.agent_id,
                    "agent_name": route_result.get("agent_name", ""),
                    "agent_self": route_result.get("agent_self", self._AGENT_SELF.get(self.agent_id, "")),
                    "trace_id": self._router_trace_id,
                    "activation_id": self._router_activation_id,
                    "session_id": self._router_session_id,
                    "display_text": route_result.get("_display", ""),
                    **self._router_bridge_context,
                })
            else:
                emit({
                    "type": "governance",
                    "event": "route_failed",
                    "agent_id": self.agent_id,
                    "session_id": self._router_session_id,
                    "trace_id": self._router_trace_id,
                    "activation_id": self._router_activation_id,
                    "error": self._build_route_block_message(route_result),
                })
            return route_result
        except Exception as e:
            logger.warning("自动路由失败: %s", e)
            emit({
                "type": "governance",
                "event": "route_failed",
                "agent_id": self.agent_id,
                "session_id": self._router_session_id,
                "error": f"自动路由失败: {e}",
            })
        return {}

    def _auto_return(self, status: str, emit: Callable) -> None:
        """执行完成后自动 return 回归硅炁。"""
        try:
            args = ["return", "--status", status]
            if self._router_activation_id:
                args.extend(["--activation-id", self._router_activation_id])
            return_result = self._router_call(args, timeout=60)
            self._update_router_bridge_context(return_result)
            emit({
                "type": "governance",
                "event": "return",
                "status": status,
                "trace_id": str(return_result.get("trace_id") or self._router_trace_id),
                "activation_id": str(return_result.get("returned_activation_id") or self._router_activation_id),
                "session_id": self._router_session_id,
                "returned_from": return_result.get("returned_from", self.agent_id),
                **self._router_bridge_context,
            })
        except Exception as e:
            logger.warning("自动回归失败: %s", e)

    def _update_router_bridge_context(self, payload: Dict[str, Any]) -> None:
        if not isinstance(payload, dict):
            return
        bridge_context: Dict[str, Any] = {}
        progress_pointer = payload.get("progress_pointer")
        if isinstance(progress_pointer, str) and progress_pointer:
            bridge_context["progress_pointer"] = progress_pointer
        handoff_min_pack = payload.get("handoff_min_pack")
        if isinstance(handoff_min_pack, dict) and handoff_min_pack:
            bridge_context["handoff_min_pack"] = handoff_min_pack
        progress_card = payload.get("progress_card")
        if isinstance(progress_card, dict) and progress_card:
            bridge_context["progress_card"] = progress_card
        if bridge_context:
            self._router_bridge_context.update(bridge_context)

    def _write_chain_log(self, result: Dict[str, Any]) -> None:
        """将每次 thinking_loop 执行记录到链路日志。"""
        chain_dir = BASE_DIR / "data" / "chain_logs"
        chain_dir.mkdir(parents=True, exist_ok=True)

        from datetime import datetime, timezone
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        log_file = chain_dir / f"{today}.jsonl"

        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "agent_id": self.agent_id,
            "agent_name": self._AGENT_NAMES.get(self.agent_id, "unknown"),
            "task_type": self.task_type,
            "phase": "recon" if self.recon_only else "exec",
            "model_config": self._resolved_model_id,
            "session_id": self._router_session_id,
            "trace_id": self._router_trace_id,
            "activation_id": self._router_activation_id,
            "status": "success" if result.get("ok") else "error",
            "tool_calls": result.get("tool_calls", 0),
            "iterations": result.get("iterations", 0),
            "duration_ms": result.get("duration_ms", 0),
            "usage": self._total_usage,
        }
        try:
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as e:
            logger.warning("链路日志写入失败: %s", e)

    def _track_usage(self, model_response: Dict[str, Any]) -> None:
        """累计模型调用的 token 用量。兼容 OpenAI/豆包/Gemini 等不同字段名。"""
        usage = model_response.get("usage", {})
        if usage:
            prompt = usage.get("prompt_tokens", 0) or usage.get("input_tokens", 0)
            completion = usage.get("completion_tokens", 0) or usage.get("output_tokens", 0)
            total = usage.get("total_tokens", 0) or (prompt + completion)
            self._total_usage["prompt_tokens"] += prompt
            self._total_usage["completion_tokens"] += completion
            self._total_usage["total_tokens"] += total
            self._total_usage["calls"] += 1

    # ── GAP-03: 沙箱检查点 ──────────────────────────────────

    def _create_checkpoint(self, emit: Callable) -> bool:
        """执行阶段开始前创建 git stash 检查点。"""
        try:
            from king_console.tools.git_ops import stash_checkpoint
            r = stash_checkpoint("siqqis_core_exec_checkpoint")
            if r.get("ok"):
                self._has_checkpoint = True
                emit({"type": "governance", "event": "checkpoint", "status": "created"})
                return True
        except Exception as e:
            logger.warning("检查点创建失败（不阻塞）: %s", e)
        return False

    def _rollback_checkpoint(self, emit: Callable) -> bool:
        """验证失败时回滚到检查点。"""
        if not getattr(self, "_has_checkpoint", False):
            return False
        try:
            from king_console.tools.git_ops import stash_rollback
            r = stash_rollback()
            if r.get("ok"):
                emit({"type": "governance", "event": "rollback", "status": "restored"})
                self._has_checkpoint = False
                return True
        except Exception as e:
            logger.warning("回滚失败: %s", e)
        return False

    def _discard_checkpoint(self) -> None:
        """验证通过后丢弃检查点。"""
        if not getattr(self, "_has_checkpoint", False):
            return
        try:
            from king_console.tools.git_ops import stash_drop_top
            stash_drop_top()
            self._has_checkpoint = False
        except Exception:
            pass

    # ── GAP-10: 变更自验证 ──────────────────────────────────

    def _verify_change(self, file_path: str, emit: Callable) -> Dict[str, Any]:
        """写入操作后自动验证（lint/syntax check）。"""
        import subprocess
        from pathlib import Path as _P

        resolved = _P(file_path).resolve()
        if not str(resolved).startswith(str(BASE_DIR)):
            return {"ok": True, "skipped": True, "reason": "path_outside_project"}

        ext = resolved.suffix.lower()
        if ext not in VERIFY_EXTENSIONS:
            return {"ok": True, "skipped": True}

        checks = []
        if ext == ".py":
            r = subprocess.run(
                ["python", "-m", "py_compile", str(resolved)],
                capture_output=True, text=True, timeout=15,
                cwd=str(BASE_DIR), encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            checks.append({
                "checker": "py_compile",
                "ok": r.returncode == 0,
                "error": r.stderr.strip() if r.returncode != 0 else "",
            })
            try:
                r2 = subprocess.run(
                    ["python", "-m", "flake8", "--max-line-length=120",
                     "--select=E9,F63,F7,F82", str(resolved)],
                    capture_output=True, text=True, timeout=15,
                    cwd=str(BASE_DIR), encoding="utf-8", errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                checks.append({
                    "checker": "flake8_critical",
                    "ok": r2.returncode == 0,
                    "error": r2.stdout.strip() if r2.returncode != 0 else "",
                })
            except FileNotFoundError:
                pass
        elif ext == ".js":
            r = subprocess.run(
                ["node", "--check", str(resolved)],
                capture_output=True, text=True, timeout=15,
                cwd=str(BASE_DIR), encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            checks.append({
                "checker": "node_syntax",
                "ok": r.returncode == 0,
                "error": r.stderr.strip() if r.returncode != 0 else "",
            })
        elif ext in {".ts", ".tsx", ".jsx"}:
            return {"ok": True, "skipped": True, "reason": "ts_check_deferred"}

        all_ok = all(c["ok"] for c in checks)
        errors = [c for c in checks if not c["ok"]]

        emit({
            "type": "governance", "event": "verify",
            "ok": all_ok,
            "file": file_path,
            "checks": checks,
        })
        return {"ok": all_ok, "checks": checks, "errors": errors}


def run_thinking_loop(
    user_message: str,
    config_id: str = "",
    model_override: str = "",
    agent_id: str = "",
    task_type: str = "",
    recon_only: bool = True,
    on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """便捷入口函数。

    大王说人话 → 自动匹配智能体 → 自动选模型 → 侦察分析 → 等确认 → 执行。

    Args:
        user_message: 大王的自然语言指令
        config_id: 强制指定模型配置 ID（留空=自动路由）
        agent_id: 强制指定智能体（留空=自动匹配）
        task_type: 强制指定任务类型（留空=根据智能体推断）
        recon_only: True=侦察阶段（只读）; False=执行阶段（可写入）
    """
    loop = ThinkingLoop(
        config_id=config_id,
        model_override=model_override,
        agent_id=agent_id,
        task_type=task_type,
        recon_only=recon_only,
    )
    return loop.run(user_message, on_event=on_event)
