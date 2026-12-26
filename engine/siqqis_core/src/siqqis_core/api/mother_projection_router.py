"""
SIQQIS_CORE-only 发行包 · 母仓页面依赖投影 router

硅炁天体仪页面（/settings/siqqis）渲染依赖母仓 OneTakeMVP 的若干 API：
  - /api/governance/unknown-unknowns
  - /api/system/server-pulse（含 graph/stream/history）
  - /api/siqqis_core/patrol/status
  - /api/siqqis/context-gain/*（snapshot/graph/policy/actions）
  - /api/system/info · /api/agent-router/stats

投影铁律（SOP v0.2 · 锋利原则）：
  - 真接优先：有本地数据源（chain_logs/king_evolution/governance 文件）→ 读真实数据
  - 真实空态：无数据时返回语义明确的空态（status=unavailable + 原因），严禁捏造数值
  - 裁剪优于兜底：母仓业务能力（worker 栈/防火墙控制面）不做假投影，由前端裁剪 UI

修改前置条件:
- 若调整端点路径，需同步检查 `siqqis_core/admin_ui/js/panels/server_pulse_bus.js`、`js/siqqis_kernel_feed.js` 的 fetch 路径
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

router = APIRouter(tags=["SIQQIS_CORE Mother Projection"])


# ADR-0022 · A 类能力声明
# 能力自登记（ADR-0377 W8-Q）：本面原本只由 autopatch/registrar 写进清单，源码无声明 → 一次 --full 全量重建即蒸发。
__siqqis_core_manifest__ = {'dimension': 'governance',
 'chain': 'siqqis_core-mother-projection',
 'capabilities': [{'id': 'mother_projection_router',
                   'file': 'siqqis_core/src/siqqis_core/api/mother_projection_router.py',
                   'type': 'router',
                   'tier': 'core',
                   'health_probe': {'method': 'file_exists', 'target': 'siqqis_core/src/siqqis_core/api/mother_projection_router.py'},
                   'upstream': ['data/governance/unknown_unknowns_summary.json',
                                'data/governance/latest_check.json',
                                'data/system/server_pulse_snapshot.json',
                                'data/system/server_pulse_history.json',
                                'data/system/server_pulse_graph.json',
                                'data/king_evolution/agent_routing_state.json',
                                'data/chain_logs/',
                                'data/_governance/context_gain_actions/'],
                   'downstream': ['/api/governance/unknown-unknowns',
                                  '/api/system/server-pulse',
                                  '/api/system/server-pulse/history',
                                  '/api/system/server-pulse/graph',
                                  '/api/system/server-pulse/stream',
                                  '/api/siqqis_core/patrol/status',
                                  '/api/siqqis/context-gain/snapshot',
                                  '/api/siqqis/context-gain/graph',
                                  '/api/siqqis/context-gain/policy',
                                  '/api/siqqis/context-gain/actions/recent',
                                  '/api/siqqis/context-gain/actions/execute',
                                  '/api/system/info',
                                  '/api/agent-router/stats'],
                   'observability_surface': {'siqqis_panel': None,
                                             'api_endpoint': '/api/system/server-pulse',
                                             'rationale_if_none': '本文件是母仓投影 API 面本身 · 不挂单一 panel · 前端消费方为 '
                                                                  'siqqis_core/admin_ui/js/panels/chain_panels.js（context-gain）与 '
                                                                  'siqqis_core/admin_ui/js/siqqis_kernel_feed.js（unknown-unknowns）'},
                   'adr_trace': ['ADR-0377', 'ADR-0376'],
                   'sop_ref': 'docs/sop/UNDECLARED_CAPABILITIES_SOP.md',
                   'related_routes': [
                       '/api/agent-router/stats',
                       '/api/siqqis_core/patrol/status',
                       '/api/siqqis/context-gain/actions/execute',
                       '/api/siqqis/context-gain/actions/recent',
                       '/api/siqqis/context-gain/graph',
                       '/api/siqqis/context-gain/policy',
                       '/api/siqqis/context-gain/snapshot',
                       '/api/governance/unknown-unknowns',
                       '/api/system/info',
                   ]}]}


_BUNDLE_ROOT = Path(__file__).resolve().parents[4]
_DATA_DIR = _BUNDLE_ROOT / "data"


# ────────────────────────────────────────────
# 真实空态常量（供投影端点统一使用）
# ────────────────────────────────────────────

def _unavailable(reason: str) -> dict:
    return {"status": "unavailable", "reason": reason, "error": reason}


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# 与母仓 services/server_pulse_labels_zh.py 对齐的中文标签字典（bundle 内联）
SERVER_PULSE_LABELS_ZH = {
    "score": "总评分",
    "http_layer": "HTTP 时延",
    "gateway_pressure": "网关压力",
    "worker_health": "Worker 健康",
    "queue_depth": "队列深度",
    "cpu_usage": "CPU 占用",
    "memory_usage": "内存占用",
    "brotli_level": "压缩档位",
    "rate_limit_level": "限流档位",
    "execution_worker": "执行 Worker",
    "video_worker": "视频任务",
    "background_scheduler": "后台调度",
    "health_monitor": "健康监控",
    "startup_recovery": "启动恢复",
    "web_process": "Web 主进程",
    "task_queue": "任务队列",
    "database": "数据库",
    "dependency": "依赖",
    "dispatch": "分发",
    "consume": "消费",
    "heartbeat": "心跳",
    "write": "写入",
    "trigger": "触发",
    "scheduler_panel": "调度面板",
    "dry_run": "演练模式",
    "rollback_after": "自动回滚秒数",
    "action_records": "最近动作记录",
    "action_success": "执行成功",
    "action_failed": "执行失败",
    "confirm_action": "确认执行该调度动作？",
    "reason": "原因说明",
}


def _safe_read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return default


# ────────────────────────────────────────────
# 治理 · 无明指数（照搬母仓 governance_endpoints.py 实现）
# ────────────────────────────────────────────


@router.get("/api/governance/unknown-unknowns")
def unknown_unknowns_summary():  # PERF-ASYNC-03
    """无明指数摘要 — 读本地 data/governance/unknown_unknowns_summary.json；无数据时为真实空态（不伪造数值）。"""
    summary_path = _DATA_DIR / "governance" / "unknown_unknowns_summary.json"
    if summary_path.exists():
        try:
            return json.loads(summary_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return _unavailable("unknown_unknowns_summary.json 未生成：治理巡检未落地无明指数")


# ────────────────────────────────────────────
# 系统 · 服务器脉搏（只读投影：读本地采样缓存，无缓存 = 真实空态）
# ────────────────────────────────────────────


def _server_pulse_snapshot() -> dict:
    """读本地采样缓存；无缓存返回真实空态（不再捏造 score=0 假快照，SOP v0.2）。"""
    cached = _safe_read_json(_DATA_DIR / "system" / "server_pulse_snapshot.json", None)
    if isinstance(cached, dict) and cached:
        return cached
    return _unavailable("server_pulse 聚合器依赖母仓 worker 服务栈，本地无私采样缓存（data/system/server_pulse_snapshot.json）")


@router.get("/api/system/server-pulse")
def get_server_pulse_snapshot(refresh: bool = Query(False, description="是否强制立即采样")):  # PERF-ASYNC-03
    """服务器脉搏快照（bundle 降级投影，契约与母仓一致）。"""
    return {"ok": True, "snapshot": _server_pulse_snapshot(), "label_zh": SERVER_PULSE_LABELS_ZH}


@router.get("/api/system/server-pulse/history")
def get_server_pulse_history(
    window: str = Query("30m", description="时间窗口，例如 30m/10m/1h"),
    step: str = Query("5s", description="采样步长，例如 5s/10s"),
):  # PERF-ASYNC-03
    """服务器脉搏历史（bundle 降级：返回本地历史文件或空列表）。"""
    history_path = _DATA_DIR / "system" / "server_pulse_history.json"
    items = _safe_read_json(history_path, [])
    if not isinstance(items, list):
        items = []
    return {
        "ok": True,
        "window": window,
        "step": step,
        "items": items,
        "label_zh": SERVER_PULSE_LABELS_ZH,
    }


@router.get("/api/system/server-pulse/graph")
def get_server_pulse_graph():  # PERF-ASYNC-03
    """服务器脉搏拓扑图（读本地图文件；无图文件 = 真实空态，不再返回固定假节点图）。"""
    graph_path = _DATA_DIR / "system" / "server_pulse_graph.json"
    graph = _safe_read_json(graph_path, {})
    if isinstance(graph, dict) and graph.get("nodes"):
        return {"ok": True, "graph": graph, "label_zh": SERVER_PULSE_LABELS_ZH}
    return {"ok": True, "graph": _unavailable("无本地拓扑图：data/system/server_pulse_graph.json 未生成"), "label_zh": SERVER_PULSE_LABELS_ZH}


@router.get("/api/system/server-pulse/stream")
async def stream_server_pulse(request: Request):
    """服务器脉搏 SSE 流（bundle 降级：周期推送当前快照，保持连接不被前端视为错误）。"""

    async def _stream():
        last_ts = ""
        while True:
            if await request.is_disconnected():
                break
            snapshot = _server_pulse_snapshot()
            ts = str(snapshot.get("ts") or "")
            if ts != last_ts:
                payload = {
                    "type": "server_pulse_update",
                    "timestamp": datetime.now().isoformat(),
                    "data": snapshot,
                }
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                last_ts = ts
            else:
                yield ":keepalive\n\n"
            await asyncio.sleep(1.0)

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ────────────────────────────────────────────
# 巡检 · PATROL 状态（降级投影：前端 kernel_feed.js 契约）
# ────────────────────────────────────────────


@router.get("/api/siqqis_core/patrol/status")
def get_patrol_status():  # PERF-ASYNC-03
    """PATROL 各巡检点最近状态（读本地治理检查结果；无结果 = 真实空态，不伪造 feedback_score）。"""
    latest_check = _safe_read_json(_DATA_DIR / "governance" / "latest_check.json", {})
    if not isinstance(latest_check, dict):
        latest_check = {}
    checks = latest_check.get("checks", [])
    if not checks:
        return _unavailable("latest_check.json 未生成：PATROL 巡检尚未落地")
    governance_score = latest_check.get("governance_score", latest_check.get("score", 0))

    patrol_items = []
    for c in checks:
        check_name = c.get("check", "")
        status = c.get("status", "unknown")
        if check_name.startswith("chain_") or check_name == "pipeline_monitor_health":
            patrol_items.append({"check": check_name, "status": status, "source": "PATROL-6"})
        elif check_name == "rule_conflicts":
            patrol_items.append({"check": check_name, "status": status, "source": "rule_scan"})

    return {
        "status": "ok",
        "data": {
            "governance_score": governance_score,
            "feedback_score": None,  # 无母仓 FeedbackAnalyzer，不伪造 50.0
            "last_check": latest_check.get("timestamp") or latest_check.get("created_at", ""),
            "patrol_items": patrol_items,
            "checks_summary": {
                "total": len(checks),
                "passed": sum(1 for c in checks if c.get("status") in ("pass", "ok")),
                "failed": sum(1 for c in checks if c.get("status") == "fail"),
            },
        },
    }


# ────────────────────────────────────────────
# 上下文增益 · context-gain（真接：本地 chain_logs 驱动，契约同母仓）
# 数据源: data/chain_logs/*.jsonl → extra.context_gain_notes
# 审计:   data/_governance/context_gain_actions/*.jsonl
# ────────────────────────────────────────────

CHAIN_LOG_DIR = _DATA_DIR / "chain_logs"
ACTION_AUDIT_DIR = _DATA_DIR / "_governance" / "context_gain_actions"

POLICY = {
    "mode": "observe",
    "mode_zh": "观察",
    "impact_route": False,
    "auto_mute_low_gain": False,
    "dry_run_default": True,
    "summary_cn": "当前只观察与审计，不自动改变路由或上下文注入。",
}

ACTION_ALLOWLIST = {
    "graph.rebuild_projection": {
        "label": "重建图谱投影",
        "risk": "low",
        "default_dry_run": False,
        "message": "图谱为请求时投影，无需落私表；本次已记录刷新动作。",
    },
    "budget.request_report": {
        "label": "生成预算报告",
        "risk": "low",
        "default_dry_run": False,
        "message": "预算报告进入候选队列；当前版本先记录请求。",
    },
    "source.pin_high_gain": {
        "label": "标记高增益候选",
        "risk": "medium",
        "default_dry_run": True,
        "message": "高增益标记当前只写审计候选，不改路由。",
    },
    "source.mark_low_gain": {
        "label": "标记低增益候选",
        "risk": "medium",
        "default_dry_run": True,
        "message": "低增益标记当前只写审计候选，不删除上下文。",
    },
    "source.unmark": {
        "label": "撤销候选标记",
        "risk": "low",
        "default_dry_run": False,
        "message": "撤销候选标记已记录。",
    },
}


# ── 审计写读 ──


def _audit_file() -> Path:
    return ACTION_AUDIT_DIR / (datetime.now().strftime("%Y-%m-%d") + ".jsonl")


def _write_action_audit(entry: dict) -> None:
    ACTION_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    path = _audit_file()
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _recent_action_audits(limit: int = 8) -> list:
    if not ACTION_AUDIT_DIR.exists():
        return []
    rows: list = []
    files = sorted(ACTION_AUDIT_DIR.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:7]
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                rows.append(obj)
                if len(rows) >= limit:
                    return rows
    return rows


# ── chain_logs 读取（带 60s 缓存，同母仓 _iter_recent_chain_entries） ──

_CHAIN_ENTRIES_CACHE: list = []
_CHAIN_ENTRIES_TS: float = 0.0
_CHAIN_ENTRIES_TTL: float = 60.0
_CHAIN_ENTRIES_LOCK = threading.Lock()


def _iter_recent_chain_entries(max_files: int = 80) -> list:
    global _CHAIN_ENTRIES_CACHE, _CHAIN_ENTRIES_TS
    now = time.monotonic()
    with _CHAIN_ENTRIES_LOCK:
        if _CHAIN_ENTRIES_CACHE and now - _CHAIN_ENTRIES_TS < _CHAIN_ENTRIES_TTL:
            return _CHAIN_ENTRIES_CACHE
    if not CHAIN_LOG_DIR.exists():
        return []
    try:
        files = sorted(
            (p for p in CHAIN_LOG_DIR.glob("*.jsonl") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:max_files]
    except OSError:
        return []
    entries: list = []
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict):
                entries.append(entry)
    result = sorted(entries, key=lambda e: str(e.get("ts") or ""), reverse=True)
    with _CHAIN_ENTRIES_LOCK:
        _CHAIN_ENTRIES_CACHE = result
        _CHAIN_ENTRIES_TS = time.monotonic()
    return result


def _normalize_notes(raw) -> list:
    if raw is None or raw == "" or raw == []:
        return []
    if isinstance(raw, (list, tuple)):
        out: list = []
        for item in raw:
            text = str(item).strip()
            if text and text not in out:
                out.append(text[:200])
        return out[:5]
    text = str(raw).strip()
    return [text[:400]] if text else []


def build_context_gain_snapshot(*, limit: int = 12, session_id: str = "") -> dict:
    safe_limit = max(1, min(int(limit or 12), 50))
    session_filter = (session_id or "").strip()
    items: list = []
    for entry in _iter_recent_chain_entries():
        if session_filter and str(entry.get("session_id") or "") != session_filter:
            continue
        extra = entry.get("extra") if isinstance(entry.get("extra"), dict) else {}
        notes = _normalize_notes(extra.get("context_gain_notes") if isinstance(extra, dict) else None)
        if not notes:
            continue
        items.append(
            {
                "ts": entry.get("ts") or "",
                "trace_id": entry.get("trace_id") or "",
                "session_id": entry.get("session_id") or "",
                "agent_id": entry.get("agent_id") or "",
                "status": entry.get("status") or "",
                "summary": entry.get("summary") or entry.get("conclusion") or "",
                "notes": notes,
                "files_touched": (entry.get("files_touched") or [])[:5],
            }
        )
        if len(items) >= safe_limit:
            break
    latest_note = items[0]["notes"][0] if items and items[0].get("notes") else ""
    # 十六期（ADR-0386 §11.5 大王裁“给清明尺定真度量”）：清明度 = 近 N 条增益记录中
    #   status=success 且 notes 非空的占比（0~1）——“记下来的增益里有多少真成了”。
    #   与 note_count（计数）不同物：计数不是尺，占比才是度量。无记录时 None（前端显 —，不显 0）。
    clarity = (round(sum(1 for x in items
                         if x.get("status") == "success" and x.get("notes")) / max(1, len(items)), 3)
               if items else None)
    return {
        "ok": True,
        "has_notes": bool(items),
        "note_count": sum(len(x.get("notes") or []) for x in items),
        "item_count": len(items),
        "clarity_score": clarity,
        "clarity_basis": "status=success 且 notes 非空的记录占比（ADR-0386 §11.5；与 note_count 计数不同物）",
        "latest_note": latest_note,
        "latest_ts": items[0]["ts"] if items else "",
        "summary_cn": ("最近上下文增益已记录" if items else "暂无上下文增益记录"),
        "items": items,
        "source_meta": {
            "source_path": "data/chain_logs",
            "freshness_basis": "chain_log.extra.context_gain_notes",
            "limit": safe_limit,
            "session_id": session_filter,
        },
    }


def _node(node_id: str, label: str, kind: str, domain: str, status: str = "normal", **extra) -> dict:
    out = {"id": node_id, "label": label, "kind": kind, "domain": domain, "status": status}
    out.update(extra)
    return out


def _edge(source: str, target: str, kind: str, label: str) -> dict:
    return {"source": source, "target": target, "kind": kind, "label": label}


def _source_label_for_note(note: str, agent_id: str) -> tuple:
    text = note.lower()
    if "gate" in text or "门禁" in note:
        return "source:gate", "gate.perception"
    if "spot_check" in text or "测试" in note or "pytest" in text:
        return "source:verification", "验证反馈"
    if "server_pulse" in text or "服务器脉搏" in note:
        return "source:server_pulse", "服务器脉搏设计"
    if "firewall" in text or "攻性防壁" in note:
        return "source:firewall", "攻性防壁设计"
    if "sop" in text:
        return "source:sop", "SOP"
    if "ssot" in text or "docs/" in text:
        return "source:docs", "设计文档"
    return f"source:agent:{agent_id or 'unknown'}", agent_id or "链路智能体"


def build_context_gain_graph(*, limit: int = 12, session_id: str = "") -> dict:
    snapshot = build_context_gain_snapshot(limit=limit, session_id=session_id)
    nodes: dict = {
        "root:context_gain": _node(
            "root:context_gain", "上下文增益", "root", "reasoning",
            "normal" if snapshot["has_notes"] else "empty",
            description="哪些上下文让判断更清楚",
        )
    }
    edges: list = []
    unique_sources: set = set()
    for item in snapshot["items"]:
        trace = str(item.get("trace_id") or "unknown")
        agent = str(item.get("agent_id") or "unknown")
        packet_id = f"packet:{trace}"
        action_id = f"action:{trace}"
        evidence_id = f"evidence:{trace}"
        sink_id = f"sink:{trace}"
        nodes[packet_id] = _node(packet_id, f"链路包 {trace[:8]}", "packet", "input", "normal", trace_id=trace)
        nodes[action_id] = _node(action_id, "return 收尾", "action", "control", "normal", trace_id=trace)
        nodes[evidence_id] = _node(evidence_id, item.get("status") or "已记录", "evidence", "verification", "normal")
        nodes[sink_id] = _node(sink_id, "短记忆/链路日志", "sink", "memory", "normal")
        edges.append(_edge("root:context_gain", packet_id, "contains", "记录"))
        edges.append(_edge(packet_id, action_id, "routed_to", "触发动作"))
        edges.append(_edge(action_id, evidence_id, "verified_by", "状态验证"))
        edges.append(_edge(action_id, sink_id, "fed_back_to", "反哺"))
        for idx, note in enumerate(item.get("notes") or []):
            source_id, source_label = _source_label_for_note(str(note), agent)
            decision_id = f"decision:{trace}:{idx}"
            unique_sources.add(source_id)
            nodes[source_id] = _node(source_id, source_label, "source", "input", "normal")
            nodes[decision_id] = _node(
                decision_id, str(note)[:28], "decision", "reasoning", "normal",
                note=note, action_refs=["source.pin_high_gain", "source.mark_low_gain"],
            )
            edges.append(_edge(source_id, decision_id, "influenced", "影响判断"))
            edges.append(_edge(decision_id, packet_id, "fed_into", "进入链路包"))

    domain_order = [
        ("input", "信源"), ("reasoning", "判断"), ("verification", "验证"),
        ("memory", "记忆"), ("control", "控制"),
    ]
    return {
        "ok": True,
        "nodes": list(nodes.values()),
        "edges": edges,
        "domains": [{"id": d, "label": label} for d, label in domain_order],
        "summary": {
            "gain_events": snapshot["note_count"],
            "item_count": snapshot["item_count"],
            "high_gain_sources": len(unique_sources),
            "low_gain_candidates": 0,
            "stale_sources": 0,
            "mode": POLICY["mode"],
            "mode_zh": POLICY["mode_zh"],
        },
        "source_meta": snapshot["source_meta"],
        "empty_message_cn": (
            "" if snapshot["has_notes"] else "暂无上下文增益图谱；return --trace 写入 context_gain_notes 后会自动投影。"
        ),
    }


@router.get("/api/siqqis/context-gain/snapshot")
def context_gain_snapshot(limit: int = Query(12, ge=1, le=50), session_id: str | None = Query(None)):  # PERF-ASYNC-03
    return build_context_gain_snapshot(limit=limit, session_id=session_id or "")


@router.get("/api/siqqis/context-gain/graph")
def context_gain_graph(limit: int = Query(12, ge=1, le=50), session_id: str | None = Query(None)):  # PERF-ASYNC-03
    return build_context_gain_graph(limit=limit, session_id=session_id or "")


@router.get("/api/siqqis/context-gain/policy")
def context_gain_policy():  # PERF-ASYNC-03
    return {**POLICY, "actions": [{"id": action, **meta} for action, meta in ACTION_ALLOWLIST.items()]}


@router.get("/api/siqqis/context-gain/actions/recent")
def context_gain_recent_actions(limit: int = Query(8, ge=1, le=50)):  # PERF-ASYNC-03
    return {"ok": True, "items": _recent_action_audits(limit=limit)}


@router.post("/api/siqqis/context-gain/actions/execute")
def context_gain_execute_action(payload: dict = Body(default_factory=dict)):  # PERF-ASYNC-03
    action = str(payload.get("action") or "").strip()
    if action not in ACTION_ALLOWLIST:
        raise HTTPException(status_code=400, detail=f"action not allowed: {action}")
    meta = ACTION_ALLOWLIST[action]
    dry_run = bool(payload.get("dry_run", meta.get("default_dry_run", True)))
    target = payload.get("target") if isinstance(payload.get("target"), dict) else {}
    reason = str(payload.get("reason") or "").strip()[:240]
    entry = {
        "ts": _now_utc(),
        "type": "context_gain_action",
        "action": action,
        "label": meta["label"],
        "actor": str(payload.get("actor") or "siqqis"),
        "dry_run": dry_run,
        "target": target,
        "reason": reason,
        "result": "dry_run_recorded" if dry_run else "recorded",
        "rollback_ref": "audit_only",
    }
    _write_action_audit(entry)
    return {"ok": True, "action": action, "label": meta["label"], "dry_run": dry_run, "message": meta["message"], "audit": entry}


# ────────────────────────────────────────────
# 系统信息 · system/info（真接：本地运行时真实数据）
# ────────────────────────────────────────────


@router.get("/api/system/info")
def system_info():  # PERF-ASYNC-03
    """系统信息：本地进程/启动时间/数据根/发行包版本（全部真实值）。"""
    import platform

    return {
        "ok": True,
        "process": {
            "pid": os.getpid(),
            "hostname": platform.node(),
            "platform": platform.platform(),
            "python": platform.python_version(),
        },
        "server": {
            "started": _server_started_at(),
            "data_root": str(_DATA_DIR),
            "bundle_root": str(_BUNDLE_ROOT),
        },
        "version": _read_bundle_version(),
    }


_server_started_ts: float = time.time()


def _server_started_at() -> str:
    return datetime.fromtimestamp(_server_started_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _read_bundle_version() -> str:
    manifest = _safe_read_json(_BUNDLE_ROOT / "bundle_manifest.json", {})
    return str(manifest.get("bundle_version") or manifest.get("version") or "unknown")


# ────────────────────────────────────────────
# 路由统计 · agent-router/stats（真接：读本地路由状态历史）
# ────────────────────────────────────────────


@router.get("/api/agent-router/stats")
def agent_router_stats():  # PERF-ASYNC-03
    """路由统计：聚合本地 data/king_evolution/agent_routing_state.json 的 history（与母仓同构）。"""
    from collections import defaultdict

    state = _safe_read_json(_DATA_DIR / "king_evolution" / "agent_routing_state.json", {})
    if not isinstance(state, dict):
        state = {}
    history = state.get("history") if isinstance(state.get("history"), list) else []
    agent_stats = defaultdict(lambda: {"count": 0, "total_duration": 0, "durations": []})
    for h in history:
        aid = h.get("agent", "unknown") if isinstance(h, dict) else "unknown"
        s = agent_stats[aid]
        s["count"] += 1
        dur = h.get("duration_seconds") if isinstance(h, dict) else None
        if dur is not None:
            s["total_duration"] += dur
            s["durations"].append(dur)

    total = sum(s["count"] for s in agent_stats.values())
    by_agent = [
        {
            "agent": aid,
            "count": s["count"],
            "avg_duration": (s["total_duration"] / s["count"]) if s["count"] else 0.0,
        }
        for aid, s in sorted(agent_stats.items(), key=lambda kv: kv[1]["count"], reverse=True)
    ]
    return {
        "ok": True,
        "total": total,
        "by_agent": by_agent,
        "source": "data/king_evolution/agent_routing_state.json",
    }