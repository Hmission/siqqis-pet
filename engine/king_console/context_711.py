"""
711 上下文管理器 — 七维治理驱动的智能上下文注入。

自描述: manifest 声明 → 自动关联
自验证: 注入前校验质量
自诊断: 实时监测 token/信噪比
自愈:   溢出 → 压缩/摘要
自进化: chain_log 反馈 → 调整策略
自组织: 多智能体隔离+共享
自编程: 模板效果追踪
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("king_console.context_711")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


class Context711Manager:
    """711 驱动的上下文管理器。"""

    # 遗留默认值：仅作 context_budget 不可用时的兜底，不再是预算真源（B6-4）。
    # 预算单一真源：siqqis_core/rules/context_budget.py（读模型卡片 model_contracts 槽位）。
    MAX_CONTEXT_TOKENS = 8000
    MODEL_TOKEN_LIMITS = {
        "sub_brain": 8000,
        "qwen235b_1777314480908": 8000,  # 80b 小脑（旧别名 qwen235b_awq 已废弃，ADR-0071）
        "qwen32b_awq": 16000,
        "doubao": 32000,
        "default": 8000,
    }

    @classmethod
    def get_budget(cls, model_config: str = "") -> int:
        """按模型动态调整上下文预算。

        旧实现只能查 ``MODEL_TOKEN_LIMITS`` 写死表，把 sub_brain 钉在 8000，
        而 sub_brain 今天解析为百炼 qwen3.8-flash——长上下文头寸被自缚（B6-4）。
        现委派给 ``context_budget``，失败才回落本表。
        """
        try:
            from siqqis_core.rules.context_budget import context_fill_budget

            info = context_fill_budget(model_config)
            budget = int(info.get("budget_tokens") or 0)
            if budget > 0:
                cls._last_budget_source = str(info.get("source"))
                return budget
        except Exception as e:  # 预算模块不可用不得阻断装配
            logger.warning("context_budget 不可用，回落遗留预算表: %s", e)
        cls._last_budget_source = "legacy_MODEL_TOKEN_LIMITS"
        return cls.MODEL_TOKEN_LIMITS.get(model_config, cls.MAX_CONTEXT_TOKENS)

    _last_budget_source: str = "unset"

    def __init__(self):
        self._token_usage = 0
        self._cache_hot: Dict[str, str] = {}
        self._cache_warm: Dict[str, str] = {}
        self._cache_cold: Dict[str, str] = {}
        self._cache_hits = 0
        self._cache_misses = 0

    def build_system_context(
        self,
        agent_id: str = "",
        task_hint: str = "",
        model_config: str = "",
        phase: str = "",
        trace_id: str = "",
    ) -> str:
        """构建系统上下文。根据当前智能体和任务动态注入。

        七维注入：项目身份 → 智能体身份 → 治理状态 → 链路记忆 →
                 已知陷阱 → 路由元信息 → 工具指导
        """
        # 按维度收集（带优先级），而非拼成整块后“留头砍尾”（B6-5）。
        # 旧 _compress 保留头 60% + 尾 20%，被整块砍掉的中段恰好是
        # 已知陷院(D4)与链路记忆(D5)——信息价值最高的部分反而先没。
        dims: List[Tuple[int, str, str]] = []

        # 自描述：项目身份（死守）
        dims.append((0, "项目身份", self._project_identity()))

        # 自描述：当前智能体身份（从注册表读完整信息，死守）
        if agent_id:
            agent_ctx = self._agent_context(agent_id)
            if agent_ctx:
                dims.append((0, "智能体身份", agent_ctx))

        # 自组织：链路记忆（D5）+ 自进化：已知陷院（D4）— 从 memory_bus 统一读取（本轮实时态→入动态尾）
        mem_ctx = self._memory_bus_context(agent_id, task_hint, trace_id=trace_id)
        if mem_ctx:
            dims.append((4, "记忆总线", mem_ctx))

        # 自诊断：治理状态（本轮实时态→入动态尾，且超预算时最先假掉）
        gov_ctx = self._governance_snapshot()
        if gov_ctx:
            dims.append((5, "治理状态", gov_ctx))

        # 自编程：路由元信息（让 AI 知道当前用了什么模型、什么阶段）
        if model_config or phase:
            meta = "[路由元信息]"
            if phase:
                meta += f"\n当前阶段: {'侦察分析（只读）' if phase == 'recon' else '确认执行（可写）'}"
            if model_config:
                meta += f"\n模型配置: {model_config}"
            dims.append((2, "路由元信息", meta))

        # 自愈：超预算时按维度假掉，绝不从句子中间切断
        budget = self.get_budget(model_config)
        kept, dropped = self._select_dimensions(dims, budget, agent_id=agent_id, model_config=model_config)
        full_context = "\n\n".join(kept)

        self._token_usage = len(full_context) // 2
        return full_context

    # 进入动态尾的维度（本轮实时态）：它们每轮都会变，必须排在稳定前缀之后，
    # 否则 provider 侧 prompt caching 会每轮击穿（W5a 根因）。
    DYNAMIC_DIMENSIONS = ("记忆总线", "治理状态")
    STABLE_PREFIX_END = "[以下为本轮实时态，不属于稳定前缀]"

    @staticmethod
    def _select_dimensions(
        dims: List[Tuple[int, str, str]],
        budget_tokens: int,
        *,
        agent_id: str = "",
        model_config: str = "",
    ) -> Tuple[List[str], List[str]]:
        """按维度优先级装填：超预算时先掉低优先级整维，并留痕。

        同时保证【稳定前缀 / 动态尾】分界：实时态维度一律排在
        ``STABLE_PREFIX_END`` 标记之后，前半段逐字节不变，缓存前缀才能命中。
        """
        budget_chars = budget_tokens * 2
        ordered = sorted(dims, key=lambda d: d[0])  # 数字小 = 优先级高 = 先装
        marker = Context711Manager.STABLE_PREFIX_END
        marker_cost = len(marker) + 2
        kept: List[str] = []
        dropped: List[str] = []
        used = 0
        marked = False
        for _prio, name, text in ordered:
            cost = len(text) + 2
            # 首次进入动态尾时要一并算上分界标记的开销，否则实际装填会静默超预算
            if not marked and name in Context711Manager.DYNAMIC_DIMENSIONS:
                cost += marker_cost
            if used + cost <= budget_chars:
                if not marked and name in Context711Manager.DYNAMIC_DIMENSIONS:
                    kept.append(marker)
                    used += marker_cost
                    marked = True
                kept.append(text)
                used += cost
            else:
                dropped.append(name)

        if dropped:
            logger.warning("上下文按维度假掉 %s（预算 %d tok / 已用 %d 字符）", dropped, budget_tokens, used)
            kept.append("[上下文装填提示] 因预算限制本次未装入：%s。如判断需要可自行按维名下钻。" % "、".join(dropped))
            used += 60
            if used > budget_chars:
                logger.warning("装填提示自身使总量超出预算：%d > %d 字符", used, budget_chars)
            try:
                from siqqis_core.rules import assembly_health

                assembly_health.record(
                    agent_id or "unknown",
                    "B6-5_context_dropped_dimensions",
                    detail=f"未装维度={dropped}",
                    metrics={
                        "budget_tokens": budget_tokens,
                        "used_chars": used,
                        "model_config": model_config,
                        "budget_source": Context711Manager._last_budget_source,
                    },
                )
            except Exception as e:  # 留痕失败不得影响装配
                logger.debug("assembly_health 跳过: %s", e)
        return kept, dropped

    def get_tool_instructions(self) -> str:
        """返回工具使用指导，注入到 system prompt。"""
        return (
            "你拥有以下工具能力：\n"
            "- read_file / list_dir: 读取文件和目录\n"
            "- write_file / edit_file: 创建和精确编辑文件\n"
            "- grep_search / glob_find: 搜索代码和文件\n"
            "- shell_exec: 执行受控命令（python/git/npm 等）\n"
            "- git_ops: Git 操作\n"
            "- run_governance_check: 治理检查\n"
            "- query_knowledge_graph / query_knowledge_base: 知识查询\n\n"
            "执行规则：\n"
            "1. 先搜索再修改，不要盲改\n"
            "2. edit_file 的 old_string 必须完全匹配（含缩进和空白）\n"
            "3. 修改文件前先 read_file 确认当前内容\n"
            "4. 用中文回复大王，简洁明了\n"
            "5. 每次修改后说明改了什么、为什么改\n"
        )

    def token_report(self) -> Dict[str, Any]:
        """返回当前上下文的 token 使用报告（自诊断）。"""
        budget = self.get_budget()
        return {
            "context_tokens": self._token_usage,
            "budget": budget,
            "budget_source": self._last_budget_source,
            "legacy_default_budget": self.MAX_CONTEXT_TOKENS,
            "usage_pct": round(self._token_usage / budget * 100, 1) if budget else 0.0,
        }

    # ── 内部方法 ──────────────────────────────────────────

    def _project_identity(self) -> str:
        return (
            "[项目身份]\n"
            "硅炁·SIQQIS_CORE 聚变演化链路内核 (OneTakeMVP)\n"
            "架构: 主服务 (FastAPI) + king_console (8099)\n"
            "称呼用户为「大王」，用中文回复。"
        )

    def _agent_context(self, agent_id: str) -> Optional[str]:
        """从注册表读取完整智能体身份和领域知识。

        不再只读路由状态（那只有 name），
        而是直接从 AGENT_REGISTRY 获取 summary/description/keywords，
        让 AI 完全理解自己该扮演什么角色。
        """
        try:
            from scripts.agent.agent_router_registry import AGENT_REGISTRY
            agent = AGENT_REGISTRY.get(agent_id)
            if not agent:
                return f"[当前智能体] {agent_id}（未在注册表找到）"

            parts = [
                f"[当前智能体] {agent['name']}（{agent['self']}）",
                f"身份: {agent_id}",
                f"领域: {agent.get('description', '?')}",
                f"能力: {agent.get('summary', '?')}",
            ]
            kw = agent.get("keywords", [])
            if kw:
                parts.append(f"关键词: {', '.join(kw[:10])}")
            return "\n".join(parts)
        except ImportError:
            pass

        # 降级：从运行时状态读取基本信息
        state_file = DATA_DIR / "agent_inbox" / "system_state.json"
        try:
            if state_file.exists():
                state = json.loads(state_file.read_text(encoding="utf-8"))
                routing = state.get("routing", {})
                if routing.get("current_agent") == agent_id:
                    name = routing.get("agent_name", agent_id)
                    return f"[当前智能体] {name} ({agent_id})"
        except Exception:
            pass
        return None

    def _governance_snapshot(self) -> Optional[str]:
        """读取最新治理快照。"""
        state_file = DATA_DIR / "agent_inbox" / "system_state.json"
        try:
            if state_file.exists():
                state = json.loads(state_file.read_text(encoding="utf-8"))
                score = state.get("governance_score", "?")
                uncommitted = state.get("uncommitted_changes", 0)
                return f"[治理状态] 评分: {score}/100 | 未提交: {uncommitted}"
        except Exception:
            pass
        return None

    def _memory_bus_context(self, agent_id: str, task_hint: str, trace_id: str = "") -> Optional[str]:
        """从 memory_bus.assemble_memory_package 读取 D4（伤疤）和 D5（链路），合并为上下文字符串。"""
        try:
            from scripts.agent.memory_bus import assemble_memory_package
            tid = (trace_id or "").strip()
            pkg = assemble_memory_package(
                agent_id or "collector",
                tid,
                env="console",
                task_hint=task_hint or "",
            )
            parts = []

            # D5 链路记忆
            d5 = pkg.get("D5_prior_work") or {}
            if isinstance(d5, dict) and d5.get("status") != "cold_start":
                chain = d5.get("chain", [])
                if chain:
                    lines = []
                    for item in chain[-5:]:
                        agent = item.get("agent", item.get("agent_name", "?"))
                        status = item.get("status", "?")
                        phase = item.get("phase", "?")
                        lines.append(f"  - {agent}: {status} ({phase})")
                    if lines:
                        parts.append("[链路记忆（最近执行）]\n" + "\n".join(lines))

            # D4 伤疤记忆
            d4 = pkg.get("D4_scars") or {}
            if isinstance(d4, dict) and d4.get("status") != "cold_start":
                pitfalls = d4.get("pitfalls", [])
                if pitfalls:
                    lines = [f"  ⚠ {p.get('id', p.get('pitfall_id', '?'))}: {p.get('summary', p.get('message', '?'))}" for p in pitfalls[:5]]
                    if lines:
                        parts.append("[已知陷阱]\n" + "\n".join(lines))

            if parts:
                return "\n\n".join(parts)
        except Exception as e:
            logger.debug("memory_bus 上下文获取失败: %s", e)
        return None

    def _compress(self, text: str) -> str:
        """兼容保留：旧签名不改，但不再“留头砍尾”。

        现只在单段内部超预算时按**整行**取舍并给指针（不断句），
        维度级取舍已在 ``_select_dimensions`` 完成。
        """
        budget = self.get_budget()
        target_len = budget * 2
        if len(text) <= target_len:
            return text
        kept: List[str] = []
        used = 0
        dropped = 0
        for ln in text.splitlines():
            cost = len(ln) + 1
            if used + cost > target_len:
                dropped += 1
                continue
            kept.append(ln)
            used += cost
        if dropped:
            kept.append(f"…（余 {dropped} 行未装，原维度过大，请下钻查看）")
            logger.warning("上下文单段压缩：整行丢弃 %d 行", dropped)
        return "\n".join(kept)

    # ── Phase 5: 分层上下文缓存 ────────────────────────

    def cache_get(self, key: str) -> Optional[str]:
        """分层查找：热→温→冷。命中时提升到热缓存。"""
        if key in self._cache_hot:
            self._cache_hits += 1
            return self._cache_hot[key]
        if key in self._cache_warm:
            self._cache_hits += 1
            val = self._cache_warm.pop(key)
            self._cache_hot[key] = val
            return val
        if key in self._cache_cold:
            self._cache_hits += 1
            val = self._cache_cold.pop(key)
            self._cache_warm[key] = val
            return val
        self._cache_misses += 1
        return None

    def cache_put(self, key: str, value: str, tier: str = "hot") -> None:
        """写入缓存。tier: hot/warm/cold。"""
        if tier == "hot":
            self._cache_hot[key] = value
            self._evict_if_needed()
        elif tier == "warm":
            self._cache_warm[key] = value
        else:
            self._cache_cold[key] = value

    def _evict_if_needed(self) -> None:
        """热缓存超 20 条 → 最旧移到温缓存。温超 50 → 移到冷。冷超 100 → 丢弃。"""
        while len(self._cache_hot) > 20:
            oldest_key = next(iter(self._cache_hot))
            self._cache_warm[oldest_key] = self._cache_hot.pop(oldest_key)
        while len(self._cache_warm) > 50:
            oldest_key = next(iter(self._cache_warm))
            self._cache_cold[oldest_key] = self._cache_warm.pop(oldest_key)
        while len(self._cache_cold) > 100:
            next(iter(self._cache_cold))
            self._cache_cold.pop(next(iter(self._cache_cold)), None)

    def cache_stats(self) -> Dict[str, Any]:
        return {
            "hot": len(self._cache_hot),
            "warm": len(self._cache_warm),
            "cold": len(self._cache_cold),
            "hits": self._cache_hits,
            "misses": self._cache_misses,
            "hit_rate": round(
                self._cache_hits / max(self._cache_hits + self._cache_misses, 1), 2
            ),
        }
