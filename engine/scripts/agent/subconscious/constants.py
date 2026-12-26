"""subconscious_loader 的全局常量与静态配置。

从 `scripts/agent/subconscious_loader.py` 拆出，集中沉淀：
- 项目路径与关键数据文件位置
- L2 触发关键词、按需文档包、执行链口令
- 专工默认 bias 回落表、生产就绪阈值、模型家族枚举

这些常量在多个子模块之间共享；以此文件为 Single Source，其余模块
（sources/perception/mirrors/builders/l2）均从此 import。
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import os
from pathlib import Path

# ── 路径锚点 ─────────────────────────────────────────────────────────────
# __file__ = <root>/scripts/agent/subconscious/constants.py
#   parents[0] = subconscious
#   parents[1] = agent
#   parents[2] = scripts
#   parents[3] = <project root>
_PROJECT_ROOT: Path = Path(__file__).resolve().parents[3]

_CACHE_FILE: Path = _PROJECT_ROOT / "data" / "cognitive_distill" / "_subconscious_cache.json"
_KG_FILE: Path = _PROJECT_ROOT / "data" / "knowledge_graph.json"
_HEARTBEAT_FILE: Path = _KER() / "heartbeat.json"
_CCN_BALANCE_GLOB: str = "exp_ccn_balance_*.json"


def get_cache_file() -> Path:
    """per-session 缓存文件路径。有 DWS_SESSION 时写独立文件，防多窗口并发。"""
    sid = os.environ.get("DWS_SESSION", "")
    if sid:
        return _PROJECT_ROOT / "data" / "cognitive_distill" / f"_subconscious_cache_{sid}.json"
    return _CACHE_FILE


# ── L2 触发 & 按需文档包 ────────────────────────────────────────────────
L2_TRIGGER_KEYWORDS = frozenset(
    [
        "debug",
        "架构",
        "性能",
        "远端",
        "模型",
        "部署",
        "迁移",
        "安全",
        "隧道",
        "FRP",
        "数据库",
        "重构",
        "设计",
        "浏览器",
        "browser",
        "chrome",
        "devtools",
        "智能体调试中心",
        "agent-console",
        "唯一真相源",
        "智能体 json",
        "agent json",
    ]
)

_ON_DEMAND_DOC_PACKS = (
    {
        "path": _PROJECT_ROOT / ".cursor" / "rules" / "browser-debug.mdc",
        "keywords": (
            "浏览器",
            "browser",
            "chrome",
            "devtools",
            "浏览器mcp",
            "chrome mcp",
            "chrome-devtools",
            "页面截图",
            "控制台",
            "network",
            "智能体调试中心前端",
        ),
        "focus_lines": (
            "浏览器前端验证不可静默降级为纯 API 测试。",
            "会话必须先 acquire，长任务 heartbeat，结束后 release。",
        ),
    },
    {
        "path": _PROJECT_ROOT / "docs" / "platform" / "AGENT_JSON_SINGLE_SOURCE_OF_TRUTH_BRIEF.md",
        "keywords": (
            "唯一真相源",
            "单一真相源",
            "智能体 json",
            "agent json",
            "智能体调试中心",
            "画布",
            "默认入参",
            "参数契约",
        ),
        "focus_lines": (
            "智能体调试中心、画布、调度台、执行引擎必须只读写同一份智能体 JSON。",
            "API 配置只提供模型能力模板与平台推荐值，不能承担实例事实源。",
        ),
    },
    {
        "path": _PROJECT_ROOT / "docs" / "platform" / "AGENT_DEBUG_CONSOLE_UNIFIED_UPGRADE_PLAN.md",
        "keywords": (
            "智能体调试中心",
            "agent-console",
            "统一升级",
            "统一链路",
            "系统默认智能体",
            "旁路",
            "长短链",
        ),
        "focus_lines": (
            "智能体调试中心与画布只允许 UI 形态不同，不允许保留两套执行逻辑。",
            "系统默认智能体必须回到统一执行主链，不能继续走 system direct 旁路。",
        ),
    },
)

# ── 执行链 & 守门口令 ───────────────────────────────────────────────────
EXEC_CHAIN_SIGNAL: str = (
    "🧠[exec_chain] gate→侦查(边界/归属/证据)→规划→执行→验证→return；" "未确认事项先收敛证据再动作。"
)

MIRROR_PLAIN_GUARDRAILS = (
    "🔒[guardrail] 未收到明确“执行/确认执行”前，仅允许侦查/分析，不进入副作用执行。",
    "🔒[guardrail] 先 gate→route，再执行；高风险/漂移时先治理后执行。",
)

# ── 生产就绪阈值 ────────────────────────────────────────────────────────
_PRODUCTION_READY_COMPLIANCE: float = 0.98
_PRODUCTION_READY_VIOLATION: float = 0.01
_PRODUCTION_READY_TOKEN_SAVINGS: float = 0.25

# ── 专工 specialist bias 回落表 ─────────────────────────────────────────
_SPECIALIST_BIAS_FALLBACK = {
    "hong-yan": ["scope_lock", "plan_first"],
    "hei-xiong-jing": ["backend_contract", "persistence_integrity"],
    "zhuo-mu-niao": ["evidence_first", "regression_hunting"],
    "ye-xiao": ["rule_guard", "risk_scan"],
    "qing-she-ya-tou": ["data_flow", "wiring_precision"],
    "hu-mei-ren": ["ui_polish", "visual_consistency"],
    "liu-yi-fei": ["canvas_domain", "pin_precision"],
    "lao-gui": ["archive_truth", "index_integrity"],
    "chuan-shan-jia": ["config_contract", "safe_rollout"],
    "nv-yao": ["fallback_analysis", "risk_estimation"],
    "di-ting": ["audit_listen", "trace_review"],
    "xie-zhi": ["compliance_check", "redline_watch"],
    "test-falcon": ["regression_testing", "visual_validation"],
    "kg-governor": ["graph_governance", "onion_engine"],
    "self-heal-medic": ["self_healing", "vitals_monitoring"],
}

# ── 模型家族枚举（perception / mirror 使用） ───────────────────────────
_OPUS_FAMILY = frozenset({"opus", "claude-opus", "claude-4-opus", "claude-4.6-opus"})
_OPUS_COMPAT_FAMILY = frozenset({"gpt-5.4", "gpt5.4"})
_CODEX_FAMILY = frozenset({"gpt_codex", "gpt-5.3-codex", "codex", "gpt5.3"})
