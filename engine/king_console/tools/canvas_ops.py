"""
画布工具面 — SIQQIS_CORE 大脑直接操作 Infinite Canvas（经本地 canvas-agent 桥）。

设计：
- 纯 HTTP 转发到 canvas-agent（默认 127.0.0.1:17371），白名单限定 3 个画布工具；
- 不 import 任何主服务模块、不写主服务代码路径（KING-ISO-2 / KING-ISO-4 合规）；
- agent 地址与 token 从 ~/.infinite-canvas/canvas-agent.json 读取（可被环境变量覆盖）。
"""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

TIMEOUT_SECONDS = 30
MAX_NODES = 60

# 白名单：只允许这些画布工具穿桥（防越权转发）
ALLOWED_TOOLS = {
    "canvas_get_state",
    "canvas_apply_ops",
    "canvas_create_generation_flow",
}

CONFIG_PATH = Path.home() / ".infinite-canvas" / "canvas-agent.json"


def _load_agent_config() -> Dict[str, str]:
    """读取 canvas-agent 连接配置（环境变量优先）。"""
    url = os.environ.get("CANVAS_AGENT_URL", "").strip()
    token = os.environ.get("CANVAS_AGENT_TOKEN", "").strip()
    if url and token:
        return {"url": url, "token": token}
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return {
            "url": str(data.get("url", "")).strip(),
            "token": str(data.get("token", "")).strip(),
        }
    except Exception:
        return {"url": url, "token": token}


def _call_agent(tool: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """把一次画布工具调用转发给 canvas-agent。"""
    if tool not in ALLOWED_TOOLS:
        return {"ok": False, "error": f"工具不在画布白名单: {tool}"}
    cfg = _load_agent_config()
    if not cfg["url"] or not cfg["token"]:
        return {
            "ok": False,
            "error": "未找到 canvas-agent 配置（~/.infinite-canvas/canvas-agent.json 或环境变量 CANVAS_AGENT_URL/TOKEN）",
        }
    body = json.dumps({"name": tool, "input": payload}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        cfg["url"].rstrip("/") + "/api/tools",
        data=body,
        headers={"content-type": "application/json", "x-canvas-agent-token": cfg["token"]},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        return {"ok": False, "error": f"画布桥调用失败: {e}"}


def _compact_state(state: Dict[str, Any]) -> Dict[str, Any]:
    """压缩画布状态，避免返回给 LLM 的内容过长。"""
    raw_nodes = state.get("nodes") or []
    nodes = []
    for n in raw_nodes[:MAX_NODES]:
        md = n.get("metadata") or {}
        nodes.append(
            {
                "id": n.get("id"),
                "type": n.get("type"),
                "title": n.get("title"),
                "x": (n.get("position") or {}).get("x"),
                "y": (n.get("position") or {}).get("y"),
                "content": str(md.get("content", ""))[:120],
            }
        )
    conns = [
        {"from": c.get("fromNodeId"), "to": c.get("toNodeId")}
        for c in (state.get("connections") or [])[:MAX_NODES]
    ]
    return {
        "hasCanvas": state.get("hasCanvas", False),
        "title": state.get("title", ""),
        "nodeCount": len(raw_nodes),
        "connectionCount": len(state.get("connections") or []),
        "nodes": nodes,
        "connections": conns,
    }


def canvas_get_state() -> Dict[str, Any]:
    """读取 Infinite Canvas 当前画布（节点/连线/数量摘要）。"""
    res = _call_agent("canvas_get_state", {})
    if not res.get("ok"):
        return res
    return {"ok": True, "state": _compact_state(res.get("result") or {})}


def canvas_apply_ops(ops: List[Dict[str, Any]]) -> Dict[str, Any]:
    """批量修改画布：add_node / connect_nodes / update_node / delete_node 等。"""
    if not isinstance(ops, list) or not ops:
        return {"ok": False, "error": "ops 必须是非空数组"}
    if len(ops) > 40:
        return {"ok": False, "error": "单次 ops 数量过多（上限 40）"}
    res = _call_agent("canvas_apply_ops", {"ops": ops})
    if not res.get("ok"):
        return res
    return {"ok": True, "applied": len(ops), "state": _compact_state(res.get("result") or {})}


def canvas_create_flow(
    prompt: str, title: str = "", mode: str = "image", x: float = 0, y: float = 0
) -> Dict[str, Any]:
    """创建一条生成流程（提示词节点 + 生成配置节点 + 自动连线）。mode: text/image/video/audio。"""
    if not prompt or not prompt.strip():
        return {"ok": False, "error": "prompt 不能为空"}
    if mode not in ("text", "image", "video", "audio"):
        return {"ok": False, "error": f"mode 非法: {mode}"}
    payload: Dict[str, Any] = {"prompt": prompt.strip(), "mode": mode, "x": x, "y": y}
    if title:
        payload["title"] = title
    res = _call_agent("canvas_create_generation_flow", payload)
    if not res.get("ok"):
        return res
    return {"ok": True, "state": _compact_state(res.get("result") or {})}