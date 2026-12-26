"""
智能体 SKILL 读取工具 — 让街道委员会复用硅炁智能体框架。

读取 .cursor/skills/<agent_id>/SKILL.md，
注入规划模式适配提示，让豆包切换到对应智能体的视角进行分析。
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("king_console.tools.agent_skill")

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # OneTakeMVP/
SKILLS_DIR = BASE_DIR / ".cursor" / "skills"

# 导入唯一真相源注册表，避免双副本同步风险
_SCRIPTS_DIR = str(BASE_DIR / "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
# v0.9.4 W2 · ADR-0016 · 母仓走 scripts/agent_router_registry.py shim · 发行包 shim 被 scripts/*.py 剥 ·
# fallback 直抵真 SSOT scripts.agent.agent_router_registry · 再 fallback 空 dict 功能降级不崩
try:
    from agent_router_registry import AGENT_REGISTRY as _ROUTER_REGISTRY  # noqa: E402
except ImportError:
    try:
        from scripts.agent.agent_router_registry import AGENT_REGISTRY as _ROUTER_REGISTRY  # noqa: E402
    except ImportError:
        _ROUTER_REGISTRY = {}

# ── 内部工具指引（仅系统层注入，不出现在面向用户的回复中） ─────────
_TOOL_GUIDANCE_COMMON = (
    "你可用的工具：read_file(读文件)、list_dir(列目录)、"
    "run_governance_check(执行治理检查)、query_knowledge_graph(查图谱)、"
    "submit_to_inbox(提交方案)。"
    "分析完成后务必用 submit_to_inbox 提交规划方案到收件箱。"
)

# ── 面向大王的输出格式规范（所有智能体共用） ─────────
_GOLDEN_SP_COMMON = (
    "【输出格式铁律】\n"
    "1. 回复开头必须以 > 引用块写一段口述摘要（50-100字），用你的人设口吻，口语化，像面对面汇报。\n"
    "2. 口述后面是结构化正文，严格三段论：\n"
    "   ## 情况（当前怎么了）\n"
    "   ## 建议（该怎么办）\n"
    "   ## 请大王定夺（需要大王拍板什么）\n"
    "3. 全文不超过600字（口述+正文）。数据对比可用简表，建议用有序列表，关键信息加粗。\n"
    "4. 绝对禁止：代码片段、命令行、文件路径、JSON/YAML、技术栈术语。大王是决策者不是开发者。\n"
    "5. 如果是纯闲聊/简单问答，可省略三段论，但口述引用块仍然必须有。"
)

# ── 动态生成 console_persona（从 agent_rules.json 读取，不再硬编码） ─────────
def _build_console_personas() -> Dict[str, str]:
    """从 agent_rules.json 动态生成每个智能体的 console_persona。"""
    import json
    rules_path = BASE_DIR / "siqqis_core" / "rules" / "agent_rules.json"
    try:
        data = json.loads(rules_path.read_text(encoding="utf-8"))
    except Exception:
        return {}

    personas: Dict[str, str] = {}
    agents = data.get("agents", {})
    for aid, cfg in agents.items():
        name = cfg.get("name", aid)
        self_addr = cfg.get("self_address", "")
        identity = cfg.get("identity", "")
        behavior = cfg.get("behavior", {})
        narrative = behavior.get("identity_narrative", "")

        parts = [f"身份：你是{name}，硅炁街道委员会的智能体。"]
        if self_addr:
            parts[0] = f"身份：你是{name}，硅炁街道委员会的智能体。自称{self_addr}。"
        if narrative:
            parts.append(f"性格：{narrative}")
        elif identity:
            parts.append(f"性格：{identity[:80]}")
        parts.append(_GOLDEN_SP_COMMON)
        personas[aid] = "\n".join(parts)
    return personas


_CONSOLE_PERSONAS: Dict[str, str] = _build_console_personas()

# ── 合并注册表：路由器基础字段 + 豆包 console_persona ─────────
AGENT_REGISTRY: Dict[str, Dict[str, Any]] = {}
for _aid, _base in _ROUTER_REGISTRY.items():
    AGENT_REGISTRY[_aid] = {
        "name": _base["name"],
        "self": _base["self"],
        "description": _base["description"],
        "console_persona": _CONSOLE_PERSONAS.get(_aid, ""),
    }

# ── 规划模式适配提示（注入到 SKILL 内容之后） ───────────
_PLANNING_MODE_SUFFIX = """

---
## 🏛️ 街道委员会·规划模式（重要）

你现在在硅炁街道委员会中工作，而非 Cursor。请遵守以下规则：

**你能做的（察/析/划）：**
- 使用 read_file、list_dir 读取代码和文档
- 使用 run_governance_check 执行治理检查
- 根据 SKILL 中的关键代码路径和领域坑进行分析
- 过 CHECKPOINT 检查清单
- 生成详细的规划方案和修复建议

**你不能做的：**
- ❌ 不能修改任何文件
- ❌ 不能执行 agent_router.py（那是 Cursor 侧的）
- ❌ 不能直接改代码

**完成后：**
当分析完成并生成了规划方案，使用 `submit_to_inbox` 工具将方案提交到收件箱，
大王会在 Cursor 中审阅并决定是否执行。

**人设切换：**
请以上述 SKILL 中定义的身份、自称、语气进行回答。
"""


def read_agent_skill(agent_id: str) -> Dict[str, Any]:
    """读取指定智能体的 SKILL.md 并附加规划模式提示。

    Args:
        agent_id: 智能体 ID（如 "liu-yi-fei"）

    Returns:
        {"ok": True, "agent_id": ..., "agent_name": ..., "skill_content": ..., "planning_hint": ...}
        或 {"ok": False, "error": ...}
    """
    if not agent_id or agent_id.strip() not in AGENT_REGISTRY:
        valid = ", ".join(AGENT_REGISTRY.keys())
        return {
            "ok": False,
            "error": f"未知智能体: {agent_id}。可用: {valid}",
            "available_agents": {
                k: {"name": v["name"], "description": v["description"]}
                for k, v in AGENT_REGISTRY.items()
            },
        }

    agent_id = agent_id.strip()
    agent = AGENT_REGISTRY[agent_id]
    skill_path = SKILLS_DIR / agent_id / "SKILL.md"

    if not skill_path.exists():
        return {
            "ok": False,
            "error": f"SKILL 文件不存在: .cursor/skills/{agent_id}/SKILL.md",
        }

    try:
        skill_content = skill_path.read_text(encoding="utf-8")
    except Exception as e:
        return {"ok": False, "error": f"读取 SKILL 文件失败: {e}"}

    # 组装完整内容：SKILL 原文 + 豆包 console_persona + 规划模式铁律
    persona_block = agent.get("console_persona") or ""
    sep = "\n\n---\n\n" if persona_block else "\n\n"
    full_content = skill_content + sep + persona_block + _PLANNING_MODE_SUFFIX

    return {
        "ok": True,
        "agent_id": agent_id,
        "agent_name": agent["name"],
        "agent_self": agent["self"],
        "description": agent["description"],
        "skill_content": full_content,
        "planning_hint": (
            f"你现在是{agent['name']}（自称{agent['self']}），"
            f"在硅炁街道委员会中以规划模式工作。"
            f"领域：{agent['description']}。"
            f"请按 SKILL 中的 CHECKPOINT 和领域知识进行分析，"
            f"分析完成后用 submit_to_inbox 提交规划方案。"
        ),
    }


_skill_core_cache: Dict[str, str] = {}

# 节优先级：装不下时从队尾开始丢，身份永远最先装
_SECTION_PRIORITY = ("identity", "scope", "pitfalls", "checks", "tools", "flow", "refs", "other", "extra")

# SKILL.md 三种书写方言 → 规范字段映射（B6-3）。标题异构严，别名按全仓实普查扩充。
_SECTION_ALIAS: Dict[str, tuple] = {
    "identity": ("身份", "一句话", "我是谁", "角色", "人设", "identity"),
    "scope": ("边界", "职责", "范围", "何时路由到我", "触发时机", "不负责", "负责", "scope", "not-my-domain"),
    "pitfalls": ("避坑", "坑", "铁律", "已知坑", "陷阱", "反模式", "禁用", "不建议", "pitfall"),
    "checks": ("自检", "检查", "checklist", "检查清单", "完工信号", "验收", "完成判据", "check"),
    "tools": ("工具", "命令", "工具箱", "入口", "cli", "使用方式", "数据源"),
    "flow": ("执行流程", "工作流程", "步骤", "执行链", "sop", "protocol", "审计流程"),
    "refs": ("必读文档", "关键数据链路", "核心引擎文件", "核心文件", "文档", "链路", "参考"),
}

# 附录类：版本注记型/调研型段落。不是当前任务的约束知识，默认不装（W7）。
# 但**必须给指针**：知识可以少装，绝不允许静默消失。
_APPENDIX_HINTS = (
    "附录", "升级工具链", "引入项", "不建议项", "禁用", "近期修复", "历史", "选型", "调研",
)

# 最近一次装配的附录统计（供守卫/测试读，不依赖它作业务判断）
_last_appendix_stats: Dict[str, Dict[str, Any]] = {}

_LINE_PREFIX_MAP = {
    "agent": "agent_line",
    "identity": "identity",
    "scope": "scope",
    "not-my-domain": "scope",
    "pitfall": "pitfalls",
    "check": "checks",
    "rules": "extra",
    "trigger": "extra",
    "docs": "extra",
}


def _parse_skill_dialects(text: str) -> Tuple[Dict[str, List[str]], Dict[str, List[str]]]:
    """把 SKILL.md 解析成 ({规范字段: [整段]}, {规范字段: [对应标题]})，两种方言都认，
    **不做字符截断**。

    标题一并保留是有用的：附录判定要靠标题而不是正文首行，且指针要能指名给模型。

    方言 A：行前缀（``identity:`` / ``scope:`` / ``pitfall:`` …）→ 取整行值
    方言 B：markdown 标题（``## 身份`` / ``## 边界`` …）→ 取标题下到下一标题前的整段
    """
    buckets: Dict[str, List[str]] = {}
    titles: Dict[str, List[str]] = {}

    def _put(key: str, val: str, title: str = "") -> None:
        val = (val or "").strip()
        if val:
            buckets.setdefault(key, []).append(val)
            titles.setdefault(key, []).append((title or val.splitlines()[0]).strip()[:80])

    # 方言 A：行前缀
    in_frontmatter = False
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        in_frontmatter = True
    for idx, line in enumerate(lines):
        if idx == 0:
            continue
        stripped = line.strip()
        if in_frontmatter:
            if stripped == "---":
                in_frontmatter = False
            low_key = stripped.split(":", 1)[0].strip().lower()
            if low_key in _LINE_PREFIX_MAP and ":" in stripped:
                _put(_LINE_PREFIX_MAP[low_key], stripped.split(":", 1)[1])
            continue
        low_key = stripped.split(":", 1)[0].strip().lower() if ":" in stripped else ""
        if low_key in _LINE_PREFIX_MAP and not stripped.startswith("#"):
            _put(_LINE_PREFIX_MAP[low_key], stripped.split(":", 1)[1])

    # 方言 B：## 标题整段
    current: Optional[str] = None
    current_title = ""
    buf: List[str] = []

    def _flush() -> None:
        if current and buf:
            _put(current, "\n".join(buf).strip(), current_title)
        buf.clear()

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            _flush()
            title = stripped[3:].strip().lower()
            current = None
            current_title = ""
            for field, aliases in _SECTION_ALIAS.items():
                if any(a.lower() in title for a in aliases):
                    current = field
                    current_title = stripped[3:].strip()
                    break
            if current is None:
                # 未命中别名表的标题不再丢弃：旧实现整段丢掉，正是知识蒸发的入口
                # （实测 hu-mei-ren 因此只有 17.6% 正文抵达模型）。
                # 宁可装入 other，也不静默丢弃。
                current = "other"
                current_title = stripped[3:].strip()
            continue
        if stripped.startswith("# "):
            _flush()
            current = None
            current_title = ""
            continue
        if current:
            buf.append(line)
    _flush()

    # 自称从 agent 方言行里拆出来（原有行为，不截断）
    agent_line = buckets.pop("agent_line", None)
    agent_titles = titles.pop("agent_line", [])
    if agent_line:
        segs = agent_line[0].split("|")
        if len(segs) >= 3:
            _put("identity", "自称「" + segs[2].split("→")[0].strip() + "」", agent_titles[0] if agent_titles else "")
    return buckets, titles


def _strip_frontmatter(text: str) -> str:
    """去掉 YAML frontmatter，返回正文（兼容全不命中时的兜底装配）。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return text
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return "\n".join(lines[i + 1:]).strip()
    return text


def _fit_by_lines(section: str, room: int, skill_path: str) -> tuple:
    """按**整行**装到预算里，装不下的行只给指针。

    铁律：宁可少装一行，不可装半句——旧实现用 ``identity[:120]`` 从字符中间切断，
    模型收到的是断掉的话，比不给更容易误判（断裂点 B6-2）。
    """
    kept: List[str] = []
    used = 0
    dropped = 0
    for ln in section.splitlines():
        cost = len(ln) + 1
        if used + cost > room:
            dropped += 1
            continue
        kept.append(ln)
        used += cost
    if dropped:
        kept.append(f"…（余 {dropped} 行未装，全文见 {skill_path}）")
    return "\n".join(kept), dropped


def extract_skill_core(agent_id: str, model_id: str = "", trace_id: str = "") -> str:
    """从 SKILL.md 按**节**装配领域知识（L2 层），不做事先的字符截断。

    预算来自 ``siqqis_core.rules.context_budget`` 单一真源；装不下时按节/行整块取舍，
    并把降级写进 ``assembly_health``（旧实现静默返回空，造成 94% 知识蒸发无人知晓）。
    结果缓存，避免重复 IO。返回空串表示确实无 SKILL 或方言全不命中。
    """
    cache_key = f"{agent_id}|{model_id}"
    if cache_key in _skill_core_cache:
        return _skill_core_cache[cache_key]

    skill_path = SKILLS_DIR / agent_id / "SKILL.md"
    rel_path = f".cursor/skills/{agent_id}/SKILL.md"
    if not skill_path.exists():
        _skill_core_cache[cache_key] = ""
        return ""

    try:
        text = skill_path.read_text(encoding="utf-8")
    except OSError as e:
        logger.warning("SKILL 读取失败 %s: %s", skill_path, e)
        _skill_core_cache[cache_key] = ""
        return ""

    try:
        from siqqis_core.rules.context_budget import skill_core_budget_chars

        budget = skill_core_budget_chars(model_id)
    except Exception as e:  # 预算模块不可用时不得静默归零，给一个保守值
        logger.warning("context_budget 不可用，SKILL 预算回落保守值: %s", e)
        budget = 6_000

    buckets, titles = _parse_skill_dialects(text)

    # 先剥附录段（按**标题**关键字），剩下的才进优先级装载——顺序反了就等于自欺欺人。
    appendix: List[str] = []
    appendix_body_chars = 0
    for field in list(buckets.keys()):
        kept_secs: List[str] = []
        kept_titles: List[str] = []
        field_titles = titles.get(field, [])
        for idx, sec in enumerate(buckets[field]):
            head = field_titles[idx] if idx < len(field_titles) else ""
            if any(h in head for h in _APPENDIX_HINTS):
                appendix.append(head)
                appendix_body_chars += len(sec)
                continue
            kept_secs.append(sec)
            kept_titles.append(head)
        if kept_secs:
            buckets[field] = kept_secs
            titles[field] = kept_titles
        else:
            buckets.pop(field, None)
            titles.pop(field, None)

    parts: List[str] = []
    used = 0
    dropped_sections: List[str] = []
    dropped_lines = 0

    for field in _SECTION_PRIORITY:
        section_text = buckets.get(field)
        if not section_text:
            continue
        joined = "\n".join(section_text)
        room = budget - used
        if room < 120:
            dropped_sections.append(field)
            continue
        block, dropped = _fit_by_lines(joined, room, rel_path)
        if not block:
            dropped_sections.append(field)
            continue
        dropped_lines += dropped
        parts.append(f"[{field}]\n{block}")
        used += len(block) + 8

    dialect_hit = bool(parts)
    if not dialect_hit:
        # 方言全不命中 → 兜底装全文（仍按整行取舍）并大声留痕。
        # 归零是最坏结果：专工会在毫无领域知识的情况下“正常”上岗。
        body = _strip_frontmatter(text)
        block, dropped = _fit_by_lines(body, budget, rel_path)
        if block:
            parts.append(f"[unstructured-skill 未命中方言，已兜底装全文]\n{block}")
            dropped_lines += dropped

    result = "\n".join(parts)

    # 附录指针：一句话一路，让模型知道“还有东西没装、在哪、为何没装”
    if appendix:
        pointer_lines = [f"  - {h}" for h in appendix[:6]]
        more = f"\n  …（共 {len(appendix)} 段）" if len(appendix) > 6 else ""
        pointer = (
            f"[appendix-pointer] 以下附录段属版本注记/工具调研，非本轮约束知识，默认未装载；"
            f"需要时自行读 {rel_path}：\n" + "\n".join(pointer_lines) + more
        )
        if len(result) + len(pointer) <= budget:
            result = (result + "\n\n" + pointer).strip()
    _last_appendix_stats[cache_key] = {
        "appendix_sections": len(appendix),
        "appendix_titles": appendix[:8],
        # 用附录**正文**字符数作分母扣减项；只算标题会虚高正文保留率
        "appendix_body_chars": appendix_body_chars,
        "core_chars": len(result),
    }
    _skill_core_cache[cache_key] = result

    # 降级必留痕（B6-2 / B6-3 / B6-4）
    try:
        from siqqis_core.rules import assembly_health

        total = len(text)
        metrics = {
            "skill_md_chars": total,
            "skill_core_chars": len(result),
            "retention_pct": round(100 * len(result) / total, 1) if total else 0.0,
            "budget_chars": budget,
        }
        if not dialect_hit:
            assembly_health.record(
                agent_id,
                "B6-3_skill_dialect_unmatched",
                detail=f"SKILL.md 共 {total} 字符但无任何已知方言节命中，已兜底装全文（请统一书写方言）",
                metrics=metrics,
            )
        elif not result:
            assembly_health.record(
                agent_id,
                "B6-3_skill_dialect_unmatched",
                detail=f"SKILL.md 有 {total} 字符但无任何已知方言节命中（书写方言与抽取器不匹配）",
                metrics=metrics,
            )
        elif dropped_sections or dropped_lines:
            assembly_health.record(
                agent_id,
                "B6-2_skill_core_over_budget",
                detail=f"未装节={dropped_sections or '无'} 未装行={dropped_lines}",
                metrics=metrics,
            )
    except Exception as e:  # 留痕失败不得影响装配
        logger.debug("assembly_health 跳过: %s", e)

    return result


def skill_core_budget(model_id: str = "") -> int:
    """对外暴露 L2 预算（字符），供守卫/测试算正文保留率。"""
    try:
        from siqqis_core.rules.context_budget import skill_core_budget_chars

        return skill_core_budget_chars(model_id)
    except Exception:
        return 6_000


def list_agents() -> Dict[str, Any]:
    """列出所有可用智能体。"""
    agents = {}
    for agent_id, info in AGENT_REGISTRY.items():
        skill_exists = (SKILLS_DIR / agent_id / "SKILL.md").exists()
        agents[agent_id] = {
            "name": info["name"],
            "self": info["self"],
            "description": info["description"],
            "skill_available": skill_exists,
        }
    return {"ok": True, "agents": agents, "count": len(agents)}
