"""
Action 执行框架 — 三校验 + 执行闭环 + 审计日志。

所有修改文件的操作应通过此框架的校验链：
  1. 权限校验：操作者是否有权限修改目标文件
  2. 参数校验：参数格式/类型/范围是否合法
  3. 后果评估：操作是否可能造成破坏性影响

使用方式（在专工 SKILL 执行标准中引用）：
  from utils.action_executor import validate_action, log_action

  result = validate_action(agent_id, action_type, target_path)
  if not result["allowed"]:
      # 报告拦截原因
  else:
      # 执行操作
      log_action(agent_id, action_type, target_path, status="success")

前端路径从 config/frontend_source_map.json 的 source_root 读取。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_SOURCE_MAP_PATH = BASE_DIR / "config" / "frontend_source_map.json"


def _get_frontend_path_prefixes() -> list[str]:
    """从 SSOT 读取前端路径前缀（用于权限白名单）。"""
    if not FRONTEND_SOURCE_MAP_PATH.exists():
        return []
    try:
        data = json.loads(FRONTEND_SOURCE_MAP_PATH.read_text(encoding="utf-8"))
        root = data.get("source_root", "human_review/web_ui/src")
        return [root.rstrip("/") + "/"]
    except Exception:
        return []


from database.storage_bridge import storage

# ============================================================
# 权限白名单（每个智能体可操作的路径前缀）
# 前端路径从 config/frontend_source_map.json 读取
# ============================================================
_FRONTEND_PREFIXES = _get_frontend_path_prefixes()

AGENT_PATH_WHITELIST: dict[str, list[str]] = {
    "liu-yi-fei": [
        *_FRONTEND_PREFIXES,
        "agents/register_", "services/node_executors/",
        "services/workflow_engine_node_handlers.py",
    ],
    "hu-mei-ren": [
        "human_review/web_ui/static/css/", "human_review/web_ui/static/js/dazhi_",
        *_FRONTEND_PREFIXES,
        "dashboard_center/web_ui/templates",
    ],
    "hei-xiong-jing": [
        "api/", "services/", "tests/",
        "services/flattened_workflow_engine.py", "services/workflow_engine_node_handlers.py",
        "config/clusters/", "data/workflows/", "pipeline/",
    ],
    "hong-yan": [
        "data/task_graph/", "scripts/agent/cognitive_map.py", "scripts/agent/task_planner.py",
    ],
    "zhuo-mu-niao": [
        "tests/", "scripts/",  # debug 可以读任何文件，但写入限于 tests/scripts
    ],
    "lao-gui": [
        "docs/", ".cursor/rules/",
    ],
    "ye-xiao": [
        "config/governance_policy.json", ".cursor/rules/",
        "king_agent_daemon.py", "scripts/governance_",
    ],
    "chuan-shan-jia": [
        "config/", "agents/register_", "agents/agent_registry.py",
    ],
    "nv-yao": [],  # 女妖是分析/规划角色，通常不直接改文件
}

# 所有智能体都可以写的公共路径
COMMON_WRITABLE = [
    "docs/_cursor_session/",
    "data/agent_inbox/",
    "data/king_evolution/",
]

# 危险操作类型
DANGEROUS_ACTIONS = {"delete", "move", "rename_dir", "bulk_replace"}


def validate_action(agent_id: str, action_type: str, target_path: str) -> dict:
    """三校验：权限 + 参数 + 后果评估。返回 {allowed, reason}。"""
    # 1. 参数校验
    if not target_path:
        return {"allowed": False, "reason": "目标路径为空"}

    # 2. 后果评估：危险操作需要额外确认
    needs_confirmation = action_type in DANGEROUS_ACTIONS

    # 3. 权限校验
    whitelist = AGENT_PATH_WHITELIST.get(agent_id, [])
    all_allowed = whitelist + COMMON_WRITABLE

    # 空白名单=不限制（如 nv-yao 分析角色）
    if not whitelist and agent_id in AGENT_PATH_WHITELIST:
        return {
            "allowed": False,
            "reason": f"{agent_id} 无文件写入权限（纯分析角色）",
        }

    path_ok = any(target_path.startswith(prefix) for prefix in all_allowed)
    if not path_ok:
        return {
            "allowed": False,
            "reason": f"{agent_id} 无权操作 {target_path}（不在白名单内）",
            "whitelist": all_allowed,
        }

    return {
        "allowed": True,
        "needs_confirmation": needs_confirmation,
        "reason": "通过三校验" + ("（危险操作需大王确认）" if needs_confirmation else ""),
    }


def log_action(agent_id: str, action_type: str, target_path: str,
               status: str = "success", detail: str = "") -> None:
    """记录操作审计日志。"""
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "agent": agent_id,
        "action": action_type,
        "target": target_path,
        "status": status,
        "detail": detail,
    }
    storage.append_action(entry)
