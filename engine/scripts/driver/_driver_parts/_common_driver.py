# -*- D-SELF-DESC -*-
# module: scripts.driver.cursor_driver
# purpose: Cursor IDE 统一驱动适配器
# modify_preconditions:
#   - 读本文件头部架构说明
#   - 读 .cursor/rules/persona.mdc 了解路由协议
# constraints:
#   - PowerShell only，subprocess 命令需兼容 Windows
#   - 不直接 import king_console（通过文件/socket 通信）
#   - 高风险操作必须经过确认门
"""
cursor_driver — Cursor IDE 统一驱动适配器

架构：
    CursorDriver (统一入口)
    ├── CursorCLIAdapter   (CLI headless 主力)
    ├── WindowsMCPAdapter   (UI 操控补充，远期)
    └── VSCodeAutoAdapter   (深度控制，按需)

    StepReporter → data/execution/current.json → 前端轮询

数据流：
    agent_router 检测开发意图
    → CursorDriver.dispatch(task)
    → 适配器执行 + StepReporter 实时写入
    → 前端轮询 /api/execution/status 展示

运维直执行：多候选 failover + 总时长预算（SIQQIS_OPS_LLM_TOTAL_TIMEOUT_SEC）；可读 king_evolution/config.json 与 8099 同源；全失败可规则 git 摘要（SIQQIS_OPS_RULE_FALLBACK）或降级 IDE/无头。
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from king_console.execution_projection import build_host_health

logger = logging.getLogger("cursor_driver")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
CURSOR_SDK_LOCAL_HOST = "cursor-sdk-local"
SUPPORTED_EXECUTION_HOSTS = {"ide", "headless", CURSOR_SDK_LOCAL_HOST}


def _sub_brain_model_fallback() -> str:
    """副脑模型名兜底（config 未解析时）。"""
    try:
        from config.sub_brain import SUB_BRAIN_MODEL

        return SUB_BRAIN_MODEL
    except Exception:
        return "frob/qwen3-coder-next:80b-a3b-q4_K_M"


def _normalize_chat_completions_url(base: str) -> str:
    b = (base or "").strip().rstrip("/")
    if not b:
        return ""
    if any(p in b for p in ("/chat/completions", "/responses")):
        return b
    return f"{b}/v1/chat/completions"


def _ops_llm_per_try_timeout_sec() -> int:
    try:
        return max(15, int(os.environ.get("SIQQIS_OPS_LLM_PER_TRY_TIMEOUT", "60")))
    except ValueError:
        return 60


def _ops_degrade_enabled() -> bool:
    v = (os.environ.get("SIQQIS_OPS_DEGRADE_TO_CURSOR", "1") or "1").strip().lower()
    return v not in ("0", "false", "no", "off")


def _ops_llm_total_budget_sec() -> float:
    """副脑多候选 POST 的总时长上限（秒），避免日常任务无限串行。"""
    try:
        v = float(os.environ.get("SIQQIS_OPS_LLM_TOTAL_TIMEOUT_SEC", "180"))
    except ValueError:
        v = 180.0
    return max(30.0, min(v, 600.0))


def _ops_rule_fallback_enabled() -> bool:
    v = (os.environ.get("SIQQIS_OPS_RULE_FALLBACK", "0") or "0").strip().lower()
    return v in ("1", "true", "yes", "on")


def _ops_rule_fallback_always() -> bool:
    v = (os.environ.get("SIQQIS_OPS_RULE_FALLBACK_ALWAYS", "0") or "0").strip().lower()
    return v in ("1", "true", "yes", "on")


def _prompt_suggests_rule_fallback(prompt: str) -> bool:
    if _ops_rule_fallback_always():
        return True
    pl = prompt.lower()
    keys_zh = ("巡检", "治理", "状态", "检查", "健康", "未提交", "分支", "摘要")
    keys_en = ("patrol", "governance", "git status", "health check")
    return any(k in prompt for k in keys_zh) or any(k in pl for k in keys_en)


def _load_king_console_persisted_llm_candidate() -> Optional[Dict[str, Any]]:
    """与 8099 设置保存同源：`data/king_evolution/config.json`（llm_endpoint/model/api_key）。"""
    from utils.storage_roots import get_king_evolution_root as _gk
    # P3 拆桥(2026-09-05): 热根统一寻址, 原硬编 ROOT / "data" / "king_evolution"
    p = PROJECT__gk() / "config.json"
    if not p.is_file():
        return None
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    raw_ep = (cfg.get("llm_endpoint") or "").strip()
    if not raw_ep:
        return None
    base = _normalize_chat_completions_url(raw_ep)
    if not base:
        return None
    model = (cfg.get("llm_model") or "").strip() or _sub_brain_model_fallback()
    key = (cfg.get("llm_api_key") or "").strip()
    localish = "localhost" in base or "127.0.0.1" in base
    if not key:
        if localish:
            api_key = "local"
        else:
            return None
    else:
        api_key = key
    return {
        "config_id": "king_console:king_evolution/config.json",
        "endpoint": base,
        "model": model,
        "api_key": api_key,
    }


def _build_ops_rule_readonly_digest() -> str:
    """无 LLM 时只读 git 摘要（不写库）。"""
    lines: List[str] = ["【运维·无 LLM 规则只读摘要】", ""]
    specs = [
        ("git status -sb", ["git", "status", "-sb"]),
        ("git diff --stat HEAD", ["git", "diff", "--stat", "HEAD"]),
    ]
    creation = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    for title, cmd in specs:
        lines.append(f"### {title}")
        try:
            r = subprocess.run(
                cmd,
                cwd=str(PROJECT_ROOT),
                capture_output=True,
                text=True,
                timeout=12,
                creationflags=creation, encoding="utf-8", errors="replace",
            )
            out = (r.stdout or "").strip()
            if r.stderr and r.returncode != 0:
                out = (out + "\n" + (r.stderr or "").strip()).strip()
            if len(out) > 4500:
                out = out[:4500] + "\n...(truncated)"
            lines.append(out or "(无输出)")
        except Exception as e:
            lines.append(f"({type(e).__name__}: {str(e)[:120]})")
        lines.append("")
    return "\n".join(lines).strip()


EXECUTION_DIR = PROJECT_ROOT / "data" / "execution"
EXECUTION_STATE_FILE = EXECUTION_DIR / "current.json"
EXECUTION_HISTORY_DIR = EXECUTION_DIR / "history"


# ─────────────────────────────────────────────────────────
# StepReporter: 执行步骤实时报告
