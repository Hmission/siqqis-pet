"""
硅炁街道委员会 —— Vue 3 浅色系仪表盘。
FastAPI/uvicorn 提供 JSON API + 静态文件服务（已从 http.server 迁移）。
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

# Tool-Calling 层（独立模块，不 import 主服务）
try:
    from king_console.tools import TOOL_DEFS, dispatch_tool
    from king_console.tools.agent_skill import AGENT_REGISTRY
    from king_console.tools.knowledge_base import match_knowledge, format_kb_context
except ImportError:
    # 兼容：如果包导入失败，尝试相对路径
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from king_console.tools import TOOL_DEFS, dispatch_tool
    from king_console.tools.agent_skill import AGENT_REGISTRY
    from king_console.tools.knowledge_base import match_knowledge, format_kb_context

# 共享常量与基础工具（同时 re-export 供外部 from king_console.server import X 兼容）
from king_console.server_shared import (  # noqa: F401
    _read_json, _write_json, _json_response,
    logger, BASE_DIR, STATIC_DIR, KING_DIR,
    HEARTBEAT_FILE, CONFIG_FILE, TASK_QUEUE_DIR,
    # ADR-0380 W2：MAIN_HEARTBEAT_FILE 已随「0 写者幽灵文件」一起退役，见 server_shared.py:25
    DATA_DIR, SYSTEM_STATE_FILE, INBOX_DIR, PENDING_INBOX_DIR,
    POLICY_FILE, OUTBOX_DIR, PROMPTS_FILE, EXECUTION_STATE_FILE,
    MIME_MAP,
)


# ── 提示词系统（统一引擎 + 文件级热加载） ──────────────────
import importlib
import king_console.chat_engine as _chat_engine_mod

_chat_engine_mtime: float = 0.0

def _hot_reload_chat_engine():
    """检查 chat_engine.py 文件修改时间，变更时自动 reload，避免重启服务器。"""
    global _chat_engine_mtime
    try:
        src = Path(_chat_engine_mod.__file__).resolve()
        mt = src.stat().st_mtime
        if mt > _chat_engine_mtime:
            if _chat_engine_mtime > 0:
                importlib.reload(_chat_engine_mod)
                logger.info("chat_engine hot-reloaded (mtime %.0f → %.0f)", _chat_engine_mtime, mt)
            _chat_engine_mtime = mt
    except Exception as e:
        logger.warning("chat_engine reload failed: %s", e)

def _load_prompts_config():
    _hot_reload_chat_engine()
    return _chat_engine_mod.load_prompts_config()

def _classify_intent(question, intent_rules=None):
    _hot_reload_chat_engine()
    try:
        from king_console.services.intent_classifier import classify_for_routing
        return classify_for_routing(question, intent_rules)
    except Exception:
        return _chat_engine_mod.classify_intent(question, intent_rules)

def _collect_template_variables_shared(intent_id=None, data_dir=None):
    _hot_reload_chat_engine()
    return _chat_engine_mod.collect_template_variables()

def _fill_template(template, variables):
    _hot_reload_chat_engine()
    return _chat_engine_mod.fill_template(template, variables)


def _build_gov_data() -> Dict:
    """构建治理分析的结构化数据，供前端直接渲染（不依赖 LLM）。"""
    _CHECK_NAMES = {
        "file_lines": "文件行数", "session_memory": "会话记忆",
        "uncommitted_changes": "未提交变更", "test_server_health": "测试服务器",
        "log_health": "日志健康", "db_health": "数据库",
        "index_staleness": "索引新鲜度", "doc_registration": "文档注册",
        "dformat_coverage": "D格式覆盖", "console_log_hygiene": "日志规范",
        "manifest_711": "711清单", "711_maturity_score": "711成熟度",
        "pitfall_coverage": "踩坑覆盖",
    }
    gov = {}
    try:
        lc_path = BASE_DIR / "data" / "governance" / "latest_check.json"
        if lc_path.exists():
            gov = json.loads(lc_path.read_text(encoding="utf-8"))
    except Exception:
        pass

    checks_list = []
    for ck in gov.get("checks", []):
        if isinstance(ck, dict):
            cid = ck.get("check", "?")
            status = ck.get("status", "unknown")
            checks_list.append({
                "id": cid,
                "name": _CHECK_NAMES.get(cid, cid),
                "status": status,
                "ok": status in ("pass",),
                "warn": status == "warn",
                "message": ck.get("message", ""),
                "violations": ck.get("violations", [])[:5],
            })

    hb = {}
    try:
        hb_path = BASE_DIR / "data" / "heartbeat.json"
        if hb_path.exists():
            hb = json.loads(hb_path.read_text(encoding="utf-8"))
    except Exception:
        pass

    return {
        "score": gov.get("governance_score", "?"),
        "passed": gov.get("passed", 0),
        "total": gov.get("total_checks", 0),
        "timestamp": gov.get("timestamp", ""),
        "daemon_status": hb.get("status", "unknown"),
        "checks": checks_list,
    }


def _detect_designated_agent(question: str) -> Optional[str]:
    """首轮检测大王是否指定智能体（如「让啄木鸟」「交给蛛四妹」），
    或通过话题关键词自动路由（如「api分析」→ 黑熊精）。
    返回 agent_id 或 None。"""
    if not question or not question.strip():
        return None
    q = question.strip()
    ql = q.lower()
    name_to_id = {info["name"]: aid for aid, info in AGENT_REGISTRY.items()}
    for prefix in ("让", "交给", "给", "叫", "由"):
        if prefix in q:
            rest = q.split(prefix, 1)[-1].strip()
            for name, aid in name_to_id.items():
                if rest.startswith(name) or rest.startswith(aid):
                    return aid
            for aid in AGENT_REGISTRY:
                if rest.startswith(aid):
                    return aid
    for aid in AGENT_REGISTRY:
        if aid in q or AGENT_REGISTRY[aid]["name"] in q:
            return aid
    _TOPIC_ROUTES = [
        ("hei-xiong-jing", ["api", "后端", "service", "服务端", "接口", "endpoint", "python服务"]),
        ("hu-mei-ren",     ["ui", "css", "样式", "动效", "前端组件", "three.js", "界面"]),
        ("qing-she-ya-tou", ["画布", "节点", "引脚", "连线", "canvas", "pin", "handle", "wiring", "流水线", "pipeline", "引擎", "执行引擎", "数据流", "端口映射", "贯通"]),
        ("hong-yan",        ["规划", "计划", "拆解", "多步任务", "plan", "任务分解", "生长"]),
        ("zhuo-mu-niao",   [
            "debug", "测试", "test", "bug", "排错", "报错", "断链", "停滞", "全面排查",
            "审计轨迹", "漏斗", "硅炁", "6d", "6维", "freshness", "heartbeat", "内核",
        ]),
        ("lao-gui",        ["文档", "doc", "索引", "知识管理"]),
        ("ye-xiao",        ["部署", "规则", "策略", "守护进程"]),
    ]
    best_agent, best_hits = None, 0
    for agent_id, keywords in _TOPIC_ROUTES:
        hits = sum(1 for kw in keywords if kw in ql)
        if hits > best_hits:
            best_hits = hits
            best_agent = agent_id
    if best_agent:
        logger.info("[DETECT] topic-based route: %s (hits=%d)", best_agent, best_hits)
    return best_agent


def _collect_template_variables() -> Dict[str, str]:
    """委托给共享引擎。"""
    return _collect_template_variables_shared()


def start_console(port: int = 8099) -> threading.Thread | None:
    """在 daemon 线程中启动 king_console FastAPI 应用。"""
    import socket

    # 预检测端口是否已被占用
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
        probe.bind(("127.0.0.1", port))
        probe.close()
    except OSError as e:
        logger.error("端口 %d 已被占用，控制台启动取消: %s", port, e)
        return None

    from king_console.server_execution import ExecutionMixin
    ExecutionMixin._load_pending_plans()

    def _run():
        import uvicorn
        from king_console.app import app
        try:
            logger.info("大王控制台已启动: http://localhost:%d", port)
            uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
        except OSError as e:
            logger.error("控制台绑定端口 %d 失败: %s", port, e)

    t = threading.Thread(target=_run, daemon=True, name="king-console")
    t.start()
    return t
