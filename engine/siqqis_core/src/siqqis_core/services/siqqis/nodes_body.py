"""
硅炁·节点详情与操控 API
从 settings_router.py 拆分，控制文件行数。
"""

import asyncio
import json
import sys
import subprocess
import time
from datetime import date
from pathlib import Path
from typing import Dict, List

from fastapi import APIRouter, Request

from siqqis_core.services.siqqis.snapshot_core import (
    BASE_DIR,
    _DATA_ROOT,
    _LOCAL_DATA,
    _SERVER_START_TIME,
    _safe_read_json,
    _safe_read_jsonl,
    _compute_node_health,
    _build_capability_genome,
    _pick_data,
)
from services.model_usage_context import usage_log_entry_token_total

nodes_router = APIRouter()


def _get_chain_logs_recent(limit: int = 5, chain: str = "", agent: str = "") -> list:
    """Read recent entries from data/chain_logs/ across all trace files."""
    chain_dir = _LOCAL_DATA / "chain_logs"  # ADR-0165
    entries = []
    if not chain_dir.exists():
        return entries
    try:
        files = sorted(chain_dir.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
        for f in files[:50]:
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                    if chain and entry.get("chain", "") != chain:
                        continue
                    if agent and entry.get("agent_id", "") != agent:
                        continue
                    ts = entry.get("ts", "")
                    entries.append(
                        {
                            "trace_id": entry.get("trace_id", f.stem),
                            "time": ts[11:16] if len(ts) > 16 else ts,
                            "timestamp": ts,
                            "agent": entry.get("agent_name", entry.get("agent_id", "")),
                            "agent_id": entry.get("agent_id", ""),
                            "status": entry.get("status", "unknown"),
                            "summary": "; ".join(entry.get("findings", [])[:2]) or entry.get("phase", ""),
                            "duration": entry.get("duration_s", 0),
                            "chain": entry.get("chain", ""),
                            "phase": entry.get("phase", ""),
                        }
                    )
                except json.JSONDecodeError:
                    pass
            if len(entries) >= limit * 3:
                break
    except Exception:
        pass
    entries.sort(key=lambda e: e.get("timestamp", ""), reverse=True)
    return entries[:limit]


def _node_chain_lookup() -> Dict[str, str]:
    """Build node_id -> chain_id lookup from genome structure."""
    genome = _build_capability_genome()
    lookup = {}
    for node in genome.get("nodes", []):
        lookup[node["id"]] = node.get("group", "unknown")
    return lookup


async def _build_node_metrics(node_id: str) -> List[dict]:
    """Build node-specific metrics list."""
    today_str = date.today().isoformat()
    router_state = _safe_read_json(_pick_data("agent_router_state.json")) or _safe_read_json(
        _pick_data("king_evolution", "agent_routing_state.json")
    )
    gov_check = _safe_read_json(_pick_data("governance", "latest_check.json"))
    loop = asyncio.get_running_loop()
    model_usage = await loop.run_in_executor(
        None, _safe_read_jsonl, _DATA_ROOT / "model_usage_unified.jsonl", 200
    )
    today_usage = [u for u in model_usage if u.get("ts", "").startswith(today_str)]
    history = router_state.get("history", [])

    if node_id == "runtime_gate":
        total = len(history)
        success = sum(1 for h in history if h.get("status") in ("success", "partial", None))
        rate = success / max(total, 1)
        return [
            {
                "key": "success_rate",
                "label": "成功率",
                "value": f"{rate:.1%}",
                "type": "progress",
                "progress": round(rate, 3),
            },
            {"key": "total_calls", "label": "总调用", "value": str(total), "type": "number"},
            {
                "key": "today_routes",
                "label": "今日路由",
                "value": str(sum(1 for h in history if h.get("routed_at", "").startswith(today_str))),
                "type": "number",
            },
            {"key": "failed", "label": "失败次数", "value": str(total - success), "type": "number"},
        ]

    if node_id == "model_router":
        calls = len(today_usage)
        errors = sum(1 for u in today_usage if not u.get("success", True))
        tokens = sum(usage_log_entry_token_total(u) for u in today_usage)
        models_used = list({u.get("model", "?") for u in today_usage})
        return [
            {"key": "calls_today", "label": "今日调用", "value": str(calls), "type": "number"},
            {"key": "error_count", "label": "错误数", "value": str(errors), "type": "number"},
            {"key": "total_tokens", "label": "总Token", "value": f"{tokens:,}", "type": "number"},
            {"key": "models_used", "label": "使用模型", "value": ", ".join(models_used[:5]) or "无", "type": "text"},
        ]

    if node_id == "pipeline_engine":
        cost_path = _DATA_ROOT / "cost" / "dispatch" / "costs" / f"{today_str}.jsonl"
        cost_entries = _safe_read_jsonl(cost_path)
        runs = len(cost_entries)
        total_cost = sum(e.get("cost_amount", 0) for e in cost_entries)
        durations = [e.get("duration_s", 0) for e in cost_entries if e.get("duration_s")]
        avg_dur = sum(durations) / max(len(durations), 1) if durations else 0
        return [
            {"key": "runs_today", "label": "今日运行", "value": str(runs), "type": "number"},
            {"key": "total_cost", "label": "总成本", "value": f"¥{total_cost:.2f}", "type": "number"},
            {"key": "avg_duration", "label": "平均耗时", "value": f"{avg_dur:.1f}s", "type": "number"},
            {"key": "success_rate", "label": "成功率", "value": "100%", "type": "progress", "progress": 1.0},
        ]

    if node_id == "eight_dim_eval":
        gov_score = gov_check.get("governance_score", 0)
        passed = gov_check.get("passed", 0)
        failed = gov_check.get("failed", 0)
        ts = gov_check.get("timestamp", "")
        return [
            {
                "key": "gov_score",
                "label": "治理分",
                "value": str(gov_score),
                "type": "progress",
                "progress": round(gov_score / 100, 3),
            },
            {"key": "passed", "label": "通过", "value": str(passed), "type": "number"},
            {"key": "failed", "label": "失败", "value": str(failed), "type": "number"},
            {"key": "last_check", "label": "上次检查", "value": ts[:16] if ts else "未知", "type": "text"},
        ]

    if node_id == "king_daemon":
        retro_state = _safe_read_json(_pick_data("king_evolution", "retrospective_state.json"))
        uptime = round(time.time() - _SERVER_START_TIME)
        hours = uptime // 3600
        minutes = (uptime % 3600) // 60
        return [
            {"key": "heartbeat", "label": "心跳", "value": "在线", "type": "status"},
            {"key": "uptime", "label": "运行时长", "value": f"{hours}h{minutes}m", "type": "text"},
            {
                "key": "retro_count",
                "label": "复盘次数",
                "value": str(retro_state.get("retrospective_count", 0)),
                "type": "number",
            },
            {
                "key": "last_retro",
                "label": "上次复盘",
                "value": (retro_state.get("last_retrospective", "")[:10] or "从未"),
                "type": "text",
            },
        ]

    if node_id == "git_governance":
        uncommitted_check = next(
            (c for c in gov_check.get("checks", []) if c.get("check") == "uncommitted_changes"), {}
        )
        uc_count = uncommitted_check.get("count", 0)
        last_git = _safe_read_json(_pick_data("governance", "last_git_governance.json"))
        return [
            {"key": "uncommitted", "label": "未提交文件", "value": str(uc_count), "type": "number"},
            {
                "key": "last_run",
                "label": "上次运行",
                "value": (last_git.get("finished_at", "")[:16] or "从未") if last_git else "从未",
                "type": "text",
            },
            {
                "key": "last_status",
                "label": "上次状态",
                "value": "成功" if last_git and last_git.get("success") else "未知",
                "type": "status",
            },
            {
                "key": "gov_score",
                "label": "治理分",
                "value": str(gov_check.get("governance_score", 0)),
                "type": "progress",
                "progress": round(gov_check.get("governance_score", 0) / 100, 3),
            },
        ]

    # Default metrics for any other node
    health_map = _compute_node_health()
    h = health_map.get(node_id, {"health": 0.5, "pulse": 0, "alert": None})
    return [
        {
            "key": "health",
            "label": "健康度",
            "value": f"{h['health']:.0%}",
            "type": "progress",
            "progress": h["health"],
        },
        {"key": "pulse", "label": "活跃度", "value": str(h["pulse"]), "type": "number"},
    ]


def _build_node_controls(node_id: str) -> List[dict]:
    """Build node-specific controls."""
    if node_id == "runtime_gate":
        return [
            {"key": "mode", "label": "模式", "type": "select", "value": "strict", "options": ["strict", "permissive"]},
        ]
    if node_id == "model_router":
        return [
            {
                "key": "strategy",
                "label": "路由策略",
                "type": "select",
                "value": "rule_based",
                "options": ["rule_based", "cost_optimized", "quality_first"],
            },
        ]
    if node_id == "eight_dim_eval":
        return [
            {"key": "auto_fix", "label": "自动修复", "type": "toggle", "value": True},
        ]
    return []


def _build_node_actions(node_id: str) -> List[dict]:
    """Build node-specific actions."""
    base_actions = []
    if node_id == "runtime_gate":
        base_actions = [
            {"key": "view_chain", "label": "查看链路"},
            {"key": "reset_stats", "label": "重置统计", "confirm": True},
        ]
    elif node_id == "model_router":
        base_actions = [
            {"key": "refresh_models", "label": "刷新模型"},
            {"key": "view_usage", "label": "查看用量"},
        ]
    elif node_id == "pipeline_engine":
        base_actions = [
            {"key": "view_runs", "label": "查看运行"},
        ]
    elif node_id == "eight_dim_eval":
        base_actions = [
            {"key": "trigger_check", "label": "立即检查", "confirm": True},
            {"key": "view_report", "label": "查看报告"},
        ]
    elif node_id == "king_daemon":
        base_actions = [
            {"key": "trigger_retro", "label": "触发复盘", "confirm": True},
            {"key": "view_heartbeat", "label": "查看心跳"},
        ]
    elif node_id == "git_governance":
        base_actions = [
            {"key": "trigger_git_governance", "label": "执行Git治理", "confirm": True},
            {"key": "view_detail", "label": "查看详情"},
        ]
    else:
        base_actions = [
            {"key": "view_detail", "label": "查看详情"},
        ]
    return base_actions


@nodes_router.get("/api/siqqis/node/{node_id}")
async def siqqis_node_detail(node_id: str):
    """节点详情 API — 返回单个节点的指标、控件、操作、审计轨迹"""
    genome = _build_capability_genome()
    node_info = None
    for n in genome.get("nodes", []):
        if n["id"] == node_id:
            node_info = n
            break
    if not node_info:
        return {"error": f"节点 {node_id} 不存在", "node_id": node_id}

    audit = _get_chain_logs_recent(limit=5)
    audit_meta = {
        "source_path": "data/chain_logs/*.jsonl",
        "time_field": "entry.ts",
        "freshness_basis": "chain_log_latest_route_return_ts",
        "latest_timestamp": audit[0].get("timestamp", "") if audit else "",
    }

    return {
        "node_id": node_id,
        "name": node_info.get("name", node_id),
        "chain": node_info.get("group", "unknown"),
        "status": node_info.get("status", "unknown"),
        "health": node_info.get("health", 0.5),
        "pulse": node_info.get("pulse", 0),
        "alert": node_info.get("alert"),
        "desc": node_info.get("desc", ""),
        "metrics": await _build_node_metrics(node_id),
        "controls": _build_node_controls(node_id),
        "actions": _build_node_actions(node_id),
        "audit_trail": audit,
        "audit_trail_meta": audit_meta,
    }


# ===================================================================
#  硅炁·节点操控 API
# ===================================================================


@nodes_router.post("/api/siqqis/node/{node_id}/action")
async def siqqis_node_action(node_id: str, request: Request):
    """执行节点操控动作"""
    body = await request.json()
    action_key = body.get("action", "")

    ACTION_DISPATCH = {
        "trigger_retro": {
            "cmd": [sys.executable, "scripts/agent/agent_router.py", "retro-done"],
            "label": "触发复盘",
        },
        "trigger_check": {
            "cmd": [sys.executable, "scripts/governance/governance_health_check.py", "--quick"],
            "label": "治理检查",
            "writer_id": "api_settings_siqqis_nodes_trigger_check",
        },
        "refresh_models": {
            "cmd": [
                sys.executable,
                "-c",
                "from api_gateway.adapters.registry import AdapterRegistry; r=AdapterRegistry.instance(); print(f'{len(r._adapters)} models loaded')",
            ],
            "label": "刷新模型状态",
        },
        "trigger_git_governance": {
            "cmd": [sys.executable, "scripts/governance/git_governance_async.py"],
            "label": "Git治理",
        },
        "reset_stats": {
            "cmd": None,
            "label": "重置统计",
        },
        "view_chain": {"cmd": None, "label": "查看链路"},
        "view_usage": {"cmd": None, "label": "查看用量"},
        "view_runs": {"cmd": None, "label": "查看运行"},
        "view_report": {"cmd": None, "label": "查看报告"},
        "view_heartbeat": {"cmd": None, "label": "查看心跳"},
        "view_detail": {"cmd": None, "label": "查看详情"},
    }

    spec = ACTION_DISPATCH.get(action_key)
    if not spec:
        return {"ok": False, "message": f"未知操作: {action_key}", "node_id": node_id}

    if spec["cmd"] is None:
        return {"ok": True, "message": f"{spec['label']}：请在面板中查看", "node_id": node_id}

    try:
        import os as _os

        _run_env = {**_os.environ}
        if spec.get("writer_id"):
            _run_env["SIQQIS_WRITER_ID"] = spec["writer_id"]
        result = subprocess.run(
            spec["cmd"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, cwd=str(BASE_DIR), env=_run_env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            output = result.stdout.strip().split("\n")
            summary = output[-1] if output else "完成"
            return {"ok": True, "message": f"{spec['label']}完成: {summary[:100]}", "node_id": node_id}
        return {"ok": False, "message": f"{spec['label']}失败: {result.stderr[:200]}", "node_id": node_id}
    except subprocess.TimeoutExpired:
        return {"ok": False, "message": f"{spec['label']}超时(30s)", "node_id": node_id}
    except Exception as e:
        return {"ok": False, "message": f"{spec['label']}异常: {str(e)[:200]}", "node_id": node_id}
