"""
共享聊天引擎 —— 主服务和硅炁街道办 (8099) 统一使用。

提取自 king_console/server.py，提供：
- 提示词配置加载
- 意图分类
- 模板变量采集 & 填充
- 模型路由
"""
from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("chat_engine")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
KING_DIR = DATA_DIR / "king_evolution"
HEARTBEAT_FILE = KING_DIR / "heartbeat.json"
CONFIG_FILE = KING_DIR / "config.json"
TASK_QUEUE_DIR = KING_DIR / "task_queue"
SYSTEM_STATE_FILE = DATA_DIR / "agent_inbox" / "system_state.json"
POLICY_FILE = BASE_DIR / "config" / "governance_policy.json"
PROMPTS_FILE = BASE_DIR / "config" / "king_daemon_prompts.json"


def _read_json(path: Path) -> Optional[Dict]:
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def load_prompts_config() -> Dict:
    """加载守护进程 LLM 提示词配置。"""
    return _read_json(PROMPTS_FILE) or {}


def classify_intent(question: str, intent_rules: list = None) -> str:
    """意图白名单分类。支持传入 intent_rules 或自动从 prompts 配置加载。

    governance_action 优先匹配——命中即返回，避免被 governance_analysis
    的宽泛关键词（如"治理"）抢走执行类表达。
    """
    if intent_rules is None:
        intent_rules = load_prompts_config().get("intent_rules", [])

    q = question.lower()

    _GOVERNANCE_ACTION_KWS = [
        "运行治理", "执行治理", "治理检查", "重算积分", "重算评分",
        "刷新711", "刷新成熟度", "效率追踪", "技能树", "治理流水线",
        "治理修复", "启动治理", "跑治理", "开始治理", "做治理",
        "治理一下", "修复治理", "治理刷新", "刷新治理",
        "立即检查治理", "立即治理", "治理执行",
        "run governance", "refresh score", "recalculate",
        "governance fix", "start governance", "trigger governance",
    ]
    if any(kw in q for kw in _GOVERNANCE_ACTION_KWS):
        return "governance_action"

    best_id, best_score = "general_chat", 0

    for rule in intent_rules:
        score = sum(1 for kw in rule.get("keywords", []) if kw in q)
        if score > best_score:
            best_score = score
            best_id = rule["id"]

    return best_id


def _collect_git_facts() -> Dict[str, str]:
    """运行 git 命令采集实时仓库状态，超时 5 秒自动降级。"""
    facts: Dict[str, str] = {}
    repo = BASE_DIR

    def _run(args: list[str], max_lines: int = 30) -> str:
        try:
            r = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=5,
                cwd=str(repo),
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            lines = r.stdout.strip().splitlines()[:max_lines]
            return "\n".join(lines) if lines else "(空)"
        except Exception as e:
            return f"(采集失败: {e})"

    facts["git_branch"] = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], 1)
    facts["git_status_summary"] = _run(
        ["git", "status", "--short"], 20
    )
    facts["git_diff_stat"] = _run(
        ["git", "diff", "--stat", "--no-color"], 20
    )
    facts["git_recent_commits"] = _run(
        ["git", "log", "--oneline", "-5", "--no-color"]
    )
    facts["git_stash_count"] = _run(["git", "stash", "list", "--oneline"], 5)

    status_lines = facts["git_status_summary"]
    n_modified = sum(1 for l in status_lines.splitlines() if l.strip() and l.strip() != "(空)")
    facts["git_uncommitted_real"] = str(n_modified)

    return facts


def collect_template_variables() -> Dict[str, str]:
    """收集所有模板变量（从系统状态、心跳、任务队列等数据源）。"""
    v: Dict[str, str] = {}

    state = _read_json(SYSTEM_STATE_FILE) or {}
    v["score"] = str(state.get("governance_score", "未知"))

    over_limit = state.get("files_over_limit", [])
    v["over_limit_count"] = str(len(over_limit))
    shown = over_limit[:5]
    v["over_limit_files"] = (
        ", ".join(str(f.get("path", f) if isinstance(f, dict) else f) for f in shown)
        + (f" ...等共{len(over_limit)}个" if len(over_limit) > 5 else "")
    ) if over_limit else "无"
    v["over_limit_list"] = (
        "\n".join(
            f"  - {f.get('path', f) if isinstance(f, dict) else f}"
            + (f" ({f.get('lines', '?')}行)" if isinstance(f, dict) else "")
            for f in over_limit[:10]
        )
    ) if over_limit else "  无超标文件"
    v["uncommitted"] = str(state.get("uncommitted_changes", "未知"))

    # 治理检查详情（含中文名称映射）
    _CHECK_NAMES = {
        "file_lines": "文件行数",
        "session_memory": "会话记忆",
        "uncommitted_changes": "未提交变更",
        "test_server_health": "测试服务器",
        "log_health": "日志健康",
        "db_health": "数据库",
        "index_staleness": "索引新鲜度",
        "doc_registration": "文档注册",
        "dformat_coverage": "D格式覆盖",
        "console_log_hygiene": "日志规范",
        "manifest_711": "711清单",
        "711_maturity_score": "711成熟度",
        "pitfall_coverage": "踩坑覆盖",
    }
    gov = _read_json(DATA_DIR / "governance" / "latest_check.json") or {}
    checks_detail = []
    problems = []
    for ck in gov.get("checks", []):
        if isinstance(ck, dict):
            cid = ck.get("check", "?")
            cname = _CHECK_NAMES.get(cid, cid)
            status = ck.get("status", "?")
            is_ok = status in ("pass", "warn")
            s = "✅" if is_ok else "❌"
            msg = ck.get("message", "")
            checks_detail.append(f"  {s} {cname}({cid}): {status}{' — ' + msg if msg else ''}")
            if not is_ok:
                problems.append(f"  - {cname}: {status}{' — ' + msg if msg else ''}")
            elif status == "warn":
                vios = ck.get("violations", [])
                detail = ", ".join(
                    f"{vi.get('path','?')}({vi.get('lines','?')}行)" for vi in vios[:3]
                ) if vios else ""
                problems.append(f"  - {cname}: 警告{' — ' + detail if detail else ''}")
    v["checks_detail"] = "\n".join(checks_detail) if checks_detail else "  暂无检查结果"
    v["critical_issues"] = "\n".join(problems) if problems else "  ✅ 全部正常，无需关注"

    total_ck = gov.get("total_checks", len(checks_detail))
    passed_ck = gov.get("passed", sum(1 for c in gov.get("checks", []) if isinstance(c, dict) and c.get("status") == "pass"))
    v["passed_ratio"] = f"{passed_ck}/{total_ck}" if total_ck else "未知"

    # 趋势
    from utils.governance_metrics import read_governance_metrics_tail

    metrics = read_governance_metrics_tail(max_lines=5)
    if metrics:
        recent_scores = [str(m.get("score", "?")) for m in metrics]
        v["trend"] = " → ".join(recent_scores)
    else:
        v["trend"] = "暂无历史数据"
    v["metrics_history"] = json.dumps(metrics, ensure_ascii=False, indent=2) if metrics else "暂无"

    # 心跳
    hb = _read_json(HEARTBEAT_FILE) or {}
    v["daemon_status"] = hb.get("status", "未运行")
    uptime = hb.get("uptime_seconds", 0)
    if isinstance(uptime, (int, float)):
        mins, secs = divmod(int(uptime), 60)
        hours, mins = divmod(mins, 60)
        v["uptime"] = f"{hours}时{mins}分{secs}秒"
    else:
        v["uptime"] = str(uptime)
    v["last_heartbeat"] = hb.get("timestamp", "未知")

    # 测试服务器
    test_healthy = state.get("test_server_healthy", None)
    v["test_server_status"] = "健康" if test_healthy else "异常或未检测"
    v["test_status"] = v["test_server_status"]

    # 任务队列
    TASK_QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    pending_files = sorted(TASK_QUEUE_DIR.glob("*.json"))
    v["pending_tasks"] = str(len(pending_files))
    tasks_list = []
    for f in pending_files[:5]:
        t = _read_json(f)
        if t:
            tasks_list.append(f"  - [{t.get('task_type', '?')}] {t.get('submitted_at', '?')}")
    v["pending_tasks_list"] = "\n".join(tasks_list) if tasks_list else "  无待处理任务"

    # 已完成任务
    processed_dir = TASK_QUEUE_DIR / "processed"
    completed = []
    if processed_dir.exists():
        for f in sorted(processed_dir.glob("*.json"), reverse=True)[:5]:
            t = _read_json(f)
            if t:
                completed.append(f"  - [{t.get('task_type', '?')}] {t.get('processed_at', '?')}")
    v["completed_tasks"] = "\n".join(completed) if completed else "  无最近完成任务"

    # 策略卡
    policy = _read_json(POLICY_FILE) or {}
    v["line_limit"] = str(
        policy.get("rules", {}).get("file_max_lines", {}).get("warn_threshold", 2000)
    )

    # 系统快照 JSON
    state_copy = {k: sv for k, sv in state.items() if k != "metrics_history"}
    v["system_state_json"] = json.dumps(state_copy, ensure_ascii=False, indent=2)[:3000]

    # 实时 Git 事实（每次查询时采集，保证数据新鲜）
    try:
        git_facts = _collect_git_facts()
        v.update(git_facts)
    except Exception as e:
        logger.warning("git facts collection failed: %s", e)
        v["git_branch"] = "采集失败"
        v["git_status_summary"] = "采集失败"
        v["git_diff_stat"] = "采集失败"
        v["git_recent_commits"] = "采集失败"
        v["git_uncommitted_real"] = "采集失败"
        v["git_stash_count"] = "采集失败"

    return v


def fill_template(template_str: str, variables: Dict[str, str]) -> str:
    """填充 {{variable}} 占位符。"""
    result = template_str
    for key, value in variables.items():
        result = result.replace("{{" + key + "}}", str(value))
    return result


def resolve_model_config(intent_id: str = "") -> Dict[str, str]:
    """解析模型路由配置，返回 {endpoint, model, api_key}。"""
    cfg = _read_json(CONFIG_FILE) or {}
    endpoint = "http://39.96.187.73:9701/v1/chat/completions"
    model_name = "frob/qwen3-coder-next:80b-a3b-q4_K_M"
    api_key = "local"
    try:
        from config.sub_brain import SUB_BRAIN_MODEL
        from king_agent_daemon import _resolve_api_gateway_config, TASK_MODEL_ROUTING
        model_name = SUB_BRAIN_MODEL
        route_id = TASK_MODEL_ROUTING.get(intent_id, cfg.get("api_config_id", "sub_brain"))
        gw = _resolve_api_gateway_config(cfg, override_config_id=route_id)
        if gw:
            endpoint = gw["endpoint"]
            if not endpoint.endswith("/chat/completions"):
                endpoint = endpoint.rstrip("/") + "/v1/chat/completions"
            model_name = gw["model"]
            api_key = gw.get("api_key") or api_key
    except Exception as e:
        logger.warning("model config resolution failed: %s", e)
    return {"endpoint": endpoint, "model": model_name, "api_key": api_key}


def _get_kg_compact_context(query: str = "") -> str:
    """P0-2: 从洋葱知识图谱获取精简上下文（≤2000 tokens），避免全量 context_711 注入。"""
    parts = []
    try:
        from scripts.search.kg_engine_impl._body import load_graph_snapshot
        graph = load_graph_snapshot(tier="lite")
        if graph:
            node_count = len(getattr(graph, "nodes", []))
            edge_count = len(getattr(graph, "edges", []))
            parts.append(f"节点总数：{node_count}，关系边数：{edge_count}")
            # 热点模块 Top5
            hot = getattr(graph, "hotspots", None)
            if hot and isinstance(hot, list) and len(hot) > 0:
                top = hot[:5]
                names = [h.get("label", h.get("id", "?")) for h in top if isinstance(h, dict)]
                if names:
                    parts.append(f"热点模块：{', '.join(names)}")
    except Exception:
        pass
    try:
        # 问谱引擎快速搜索（如有匹配词条）
        if query.strip():
            from kg_wenpu import Wenpu
            wp = Wenpu()
            result = wp.ask(query, tier="fast")
            if result and result.get("answer"):
                ans = str(result["answer"])[:800]
                parts.append(f"图谱回答：{ans}")
    except Exception:
        pass
    if not parts:
        try:
            # 最终降级：直接读 KG 摘要文件
            import json, os
            summary_path = os.path.join(os.path.dirname(__file__), "..", "data", "kg_summary.json")
            if os.path.exists(summary_path):
                with open(summary_path, "r", encoding="utf-8") as f:
                    summary = json.load(f)
                parts.append(f"节点：{summary.get('node_count', '?')}，边：{summary.get('edge_count', '?')}")
        except Exception:
            pass
    return "\n".join(parts) if parts else "（图谱数据暂不可用）"


def build_chat_context(message: str, intent_id: str) -> str:
    """组装聊天上下文（模板填充 + 知识库 + 研判结果）。返回 user_content 字符串。"""
    prompts = load_prompts_config()
    templates = prompts.get("templates", {})
    tmpl_cfg = templates.get(intent_id, templates.get("general_chat", {}))
    template_str = tmpl_cfg.get("template", "")

    # ── KG 优先查询分支（P0-2）：跳过全量模板变量，用精简图谱上下文 ──
    if intent_id == "kg_query":
        kg_context = _get_kg_compact_context(message)
        parts = []
        if template_str:
            parts.append(template_str)
        if kg_context:
            parts.append(f"[图谱Compact数据]\n{kg_context}")
        parts.append(f"[大王提问]\n{message}")
        return "\n\n".join(parts)

    filled_context = ""
    if template_str:
        try:
            variables = collect_template_variables()
            filled_context = f"[当前上下文]\n{fill_template(template_str, variables)}"
        except Exception as e:
            logger.warning("template fill failed: %s", e)

        try:
            from scripts.agent.kernel_judge import get_latest_judgment
            judgment = get_latest_judgment()
            if judgment:
                tr = judgment.get("triage", {})
                filled_context += f"\n\n[内核研判]\n级别: {tr.get('verdict', '未知')}\n原因: {tr.get('reason', '')}"
                if judgment.get("actions_taken"):
                    acts = ", ".join(a["msg"] for a in judgment["actions_taken"])
                    filled_context += f"\n已执行自愈: {acts}"
        except Exception:
            pass

    kb_context = ""
    try:
        from king_console.tools.knowledge_base import match_knowledge, format_kb_context
        kb_entries = match_knowledge(message)
        if kb_entries:
            kb_context = format_kb_context(kb_entries)
    except Exception:
        pass

    parts = []
    if filled_context:
        parts.append(filled_context)
    if kb_context:
        parts.append(f"[知识库参考]\n{kb_context}")
    parts.append(f"[大王提问]\n{message}" if (filled_context or kb_context) else message)
    return "\n\n".join(parts)


SYSTEM_PROMPTS_FILE = BASE_DIR / "king_console" / "config" / "system_prompts.json"
if not SYSTEM_PROMPTS_FILE.exists():
    SYSTEM_PROMPTS_FILE = BASE_DIR / "config" / "king_console_system_prompts.json"


def _load_system_prompts_config() -> Dict:
    """加载系统提示词多版本配置。"""
    if SYSTEM_PROMPTS_FILE.exists():
        cfg = _read_json(SYSTEM_PROMPTS_FILE)
        if cfg:
            return cfg
    return {}


def get_system_prompt(version_id: str = None) -> str:
    """返回统一的系统提示词。优先从 system_prompts.json 按 active 版本读取。"""
    cfg = _load_system_prompts_config()
    if cfg:
        versions = cfg.get("versions", {})
        vid = version_id or cfg.get("active") or cfg.get("default", "v1")
        ver = versions.get(vid, {})
        if isinstance(ver, dict) and ver.get("content"):
            return ver["content"]
    prompts = load_prompts_config()
    return prompts.get("system_prompt",
        "你是硅炁街道委员会的SIQQIS_CORE内核守护进程。用中文简洁回答。使用Markdown格式，多条目用表格，关键信息加粗。")


def get_system_prompt_versions() -> Dict:
    """返回系统提示词版本列表及当前激活版本，供 API 使用。"""
    cfg = _load_system_prompts_config()
    if not cfg:
        return {"active": "v1", "versions": {}, "current_content": get_system_prompt()}
    versions = cfg.get("versions", {})
    active = cfg.get("active") or cfg.get("default", "v1")
    ver = versions.get(active, {})
    content = ver.get("content", "") if isinstance(ver, dict) else ""
    if not content:
        content = get_system_prompt()
    return {
        "active": active,
        "default": cfg.get("default", "v1"),
        "versions": {k: {"description": v.get("description", "") if isinstance(v, dict) else ""}
                     for k, v in versions.items()},
        "current_content": content,
    }


def get_template_config(intent_id: str) -> Dict:
    """获取意图对应的模板配置。"""
    prompts = load_prompts_config()
    templates = prompts.get("templates", {})
    return templates.get(intent_id, templates.get("general_chat", {}))
