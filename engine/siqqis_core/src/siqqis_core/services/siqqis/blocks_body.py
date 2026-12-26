"""
硅炁·区块查询 + CIP链路完整性 + 演化可视化 + WebSocket实时推送
从 settings_router.py 拆分，控制文件行数。
"""

import json
import asyncio
import time as _time
from collections import defaultdict
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect

from siqqis_core.services.siqqis.snapshot_core import (
    BASE_DIR,
    _DATA_ROOT,
    _LOCAL_DATA,
    _safe_read_json,
    _safe_read_jsonl,
    _compute_node_health,
    _build_capability_genome,
    _pick_data,
)
from siqqis_core.services.kernel_orrery_service import (
    build_orrery_live_payload,
    compute_chain_scores_ssot,
    compute_ui_bridge_scores,
    evolution_history_metrics_from_genome,
)
from services.model_usage_context import usage_log_entry_token_total

blocks_router = APIRouter()


# ===================================================================
#  硅炁·区块查询 API
# ===================================================================


@blocks_router.get("/api/siqqis/blocks")
async def siqqis_blocks(limit: int = 20, chain: str = "", status: str = ""):
    """查询历史执行区块（chain_logs）"""
    chain_dir = _LOCAL_DATA / "chain_logs"  # ADR-0165
    all_entries: List[dict] = []

    if not chain_dir.exists():
        return {"blocks": [], "total": 0}

    try:
        files = sorted(chain_dir.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
        for f in files[:100]:
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                entry_chain = entry.get("chain", "")
                entry_status = entry.get("status", "")
                if chain and entry_chain != chain:
                    continue
                if status and entry_status != status:
                    continue

                all_entries.append(
                    {
                        "trace_id": entry.get("trace_id", f.stem),
                        "chain": entry_chain,
                        "agent": entry.get("agent_name", entry.get("agent_id", "")),
                        "agent_id": entry.get("agent_id", ""),
                        "status": entry_status,
                        "timestamp": entry.get("ts", ""),
                        "duration": entry.get("duration_s", 0),
                        "summary": "; ".join(entry.get("findings", [])[:3]) or entry.get("phase", ""),
                        "phase": entry.get("phase", ""),
                        "confidence": entry.get("confidence", None),
                        "files_touched": len(entry.get("files_touched", [])),
                    }
                )
    except Exception:
        pass

    all_entries.sort(key=lambda e: e.get("timestamp", ""), reverse=True)
    total = len(all_entries)
    return {"blocks": all_entries[:limit], "total": total}


@blocks_router.get("/api/siqqis/blocks/stats")
async def siqqis_block_stats():
    """区块统计仪表盘：状态分布、链路分布、成本、质量"""
    chain_dir = _LOCAL_DATA / "chain_logs"  # ADR-0165
    entries: List[dict] = []
    if chain_dir.exists():
        for f in chain_dir.glob("*.jsonl"):
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    today_str = date.today().isoformat()

    by_status: Dict[str, int] = {}
    by_chain: Dict[str, int] = {}
    by_agent: Dict[str, int] = {}
    today_count = 0
    total_duration = 0.0
    total_confidence = 0.0
    conf_count = 0
    quality_sum = 0.0
    has_errors_count = 0

    for e in entries:
        st = e.get("status", "unknown")
        by_status[st] = by_status.get(st, 0) + 1

        ch = e.get("chain", "unknown")
        by_chain[ch] = by_chain.get(ch, 0) + 1

        ag = e.get("agent_name", e.get("agent_id", "unknown"))
        by_agent[ag] = by_agent.get(ag, 0) + 1

        if e.get("ts", "").startswith(today_str):
            today_count += 1

        dur = e.get("duration_s", 0)
        if dur:
            total_duration += dur

        conf = e.get("confidence")
        if conf is not None:
            total_confidence += conf
            conf_count += 1

        errs = e.get("errors", [])
        if errs:
            has_errors_count += 1

        q = 0.5
        if e.get("status") == "success":
            q += 0.3
        if conf is not None and conf > 0.8:
            q += 0.1
        if not errs:
            q += 0.1
        quality_sum += min(q, 1.0)

    total = len(entries)
    avg_duration = round(total_duration / total, 1) if total else 0
    avg_confidence = round(total_confidence / conf_count, 2) if conf_count else 0
    avg_quality = round(quality_sum / total, 2) if total else 0
    error_rate = round(has_errors_count / total * 100, 1) if total else 0

    loop = asyncio.get_running_loop()
    model_usage = await loop.run_in_executor(
        None, _safe_read_jsonl, _DATA_ROOT / "model_usage_unified.jsonl"
    )
    total_tokens = sum(usage_log_entry_token_total(u) for u in model_usage)
    today_tokens = sum(usage_log_entry_token_total(u) for u in model_usage if u.get("ts", "").startswith(today_str))

    cost_dir = _DATA_ROOT / "cost" / "dispatch" / "costs"
    cost_today_path = cost_dir / f"{today_str}.jsonl"
    cost_entries = await loop.run_in_executor(None, _safe_read_jsonl, cost_today_path)
    total_cost = sum(c.get("cost_amount", 0) for c in cost_entries)

    top_agents = sorted(by_agent.items(), key=lambda x: x[1], reverse=True)[:5]

    return {
        "total_blocks": total,
        "today_blocks": today_count,
        "by_status": by_status,
        "by_chain": by_chain,
        "top_agents": [{"agent": a, "count": c} for a, c in top_agents],
        "avg_duration_s": avg_duration,
        "avg_confidence": avg_confidence,
        "avg_quality": avg_quality,
        "error_rate_pct": error_rate,
        "cost": {
            "today": round(total_cost, 2),
            "total_tokens": total_tokens,
            "today_tokens": today_tokens,
        },
    }


@blocks_router.get("/api/siqqis/blocks/{trace_id}")
async def siqqis_block_detail(trace_id: str):
    """单个区块完整详情"""
    chain_dir = _LOCAL_DATA / "chain_logs"  # ADR-0165
    target_file = chain_dir / f"{trace_id}.jsonl"
    entries: List[dict] = []

    if target_file.exists():
        for line in target_file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue

    if not entries:
        for f in chain_dir.glob("*.jsonl"):
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    e = json.loads(line)
                    if e.get("trace_id") == trace_id:
                        entries.append(e)
                except json.JSONDecodeError:
                    continue

    if not entries:
        return {"error": "Block not found", "trace_id": trace_id}

    timeline = []
    all_findings = []
    all_errors = []
    all_decisions = []
    all_files: set = set()
    total_duration = 0.0

    for e in entries:
        timeline.append(
            {
                "ts": e.get("ts", ""),
                "agent": e.get("agent_name", e.get("agent_id", "")),
                "phase": e.get("phase", ""),
                "status": e.get("status", ""),
                "duration_s": e.get("duration_s", 0),
                "confidence": e.get("confidence"),
            }
        )
        all_findings.extend(e.get("findings", []))
        all_errors.extend(e.get("errors", []))
        all_decisions.extend(e.get("decisions", []))
        all_files.update(e.get("files_touched", []))
        total_duration += e.get("duration_s", 0) or 0

    latest = entries[-1]
    quality = 0.5
    if latest.get("status") == "success":
        quality += 0.3
    if latest.get("confidence") and latest["confidence"] > 0.8:
        quality += 0.1
    if not all_errors:
        quality += 0.1

    loop = asyncio.get_running_loop()
    model_usage = await loop.run_in_executor(
        None, _safe_read_jsonl, _DATA_ROOT / "model_usage_unified.jsonl"
    )
    block_tokens = 0
    for u in model_usage:
        if u.get("trace_id") == trace_id:
            block_tokens += usage_log_entry_token_total(u)

    return {
        "trace_id": trace_id,
        "chain": latest.get("chain", ""),
        "status": latest.get("status", ""),
        "total_duration_s": round(total_duration, 1),
        "quality_score": round(min(quality, 1.0), 2),
        "timeline": timeline,
        "findings": all_findings,
        "errors": all_errors,
        "decisions": all_decisions,
        "files_touched": sorted(all_files),
        "tokens_used": block_tokens,
        "entry_count": len(entries),
    }


# ===================================================================
#  硅炁·CIP 链路完整性协议
# ===================================================================

# ADR-0165: CIP 验证结果 TTL 缓存，避免外部轮询触发重复全量扫描。
_cip_cache: Dict[str, tuple] = {}  # key → (data, expire_monotonic)


def _cip_cache_get(key: str) -> Optional[dict]:
    entry = _cip_cache.get(key)
    if entry is None:
        return None
    data, expire_at = entry
    if _time.monotonic() > expire_at:
        _cip_cache.pop(key, None)
        return None
    return data


def _cip_cache_set(key: str, data: dict, ttl: float) -> None:
    _cip_cache[key] = (data, _time.monotonic() + ttl)


_CIP_EXECUTOR = None


def _get_cip_executor():
    global _CIP_EXECUTOR
    if _CIP_EXECUTOR is None:
        from concurrent.futures import ThreadPoolExecutor
        _CIP_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cip")
    return _CIP_EXECUTOR


_LOCAL_CHAIN = _LOCAL_DATA / "chain_logs"


@blocks_router.get("/api/siqqis/cip/status")
async def siqqis_cip_status():
    """CIP 概览：覆盖率、完整性状态、全局哈希。30s TTL 缓存。"""
    cache_key = "cip:status"
    cached = _cip_cache_get(cache_key)
    if cached is not None:
        return cached

    loop = asyncio.get_running_loop()
    from scripts.agent.chain_logger import verify_all_chains, _get_global_prev_hash, GENESIS_HASH, load_cip_baseline
    from functools import partial

    fn = partial(verify_all_chains, sample_limit=50, data_dir=_LOCAL_CHAIN, timeout=25.0)
    try:
        result = await asyncio.wait_for(
            loop.run_in_executor(_get_cip_executor(), fn),
            timeout=28.0,
        )
    except asyncio.TimeoutError:
        result = {
            "total_traces": 0, "sampled": 0, "verified": 0, "legacy": 0, "broken": 0,
            "total_blocks": 0, "cip_blocks": 0, "cip_coverage_pct": 0,
            "valid_hashes": 0, "broken_hashes": 0, "integrity": "unknown",
            "global_prev_hash": "", "cip_baseline": None,
            "truncated": True, "error": "cip_status timed out after 28s",
        }

    result["cip_baseline"] = load_cip_baseline()
    result.pop("sample_results", None)
    _cip_cache_set(cache_key, result, ttl=30.0)
    return result


@blocks_router.get("/api/siqqis/cip/verify")
async def siqqis_cip_verify():
    """CIP 完整验证：含样本详情。60s TTL 缓存。"""
    cache_key = "cip:verify"
    cached = _cip_cache_get(cache_key)
    if cached is not None:
        return cached

    loop = asyncio.get_running_loop()
    from scripts.agent.chain_logger import verify_all_chains, load_cip_baseline
    from functools import partial

    fn = partial(verify_all_chains, sample_limit=100, data_dir=_LOCAL_CHAIN, timeout=25.0)
    try:
        result = await asyncio.wait_for(
            loop.run_in_executor(_get_cip_executor(), fn),
            timeout=28.0,
        )
    except asyncio.TimeoutError:
        result = {
            "total_traces": 0, "sampled": 0, "verified": 0, "legacy": 0, "broken": 0,
            "total_blocks": 0, "cip_blocks": 0, "cip_coverage_pct": 0,
            "valid_hashes": 0, "broken_hashes": 0, "integrity": "unknown",
            "global_prev_hash": "", "cip_baseline": None, "sample_results": [],
            "truncated": True, "error": "cip_verify timed out after 28s",
        }

    result["cip_baseline"] = load_cip_baseline()
    _cip_cache_set(cache_key, result, ttl=60.0)
    return result


@blocks_router.get("/api/siqqis/cip/trace/{trace_id}")
async def siqqis_cip_trace(trace_id: str):
    """单条trace的CIP验证。走本地路径，无缓存。"""
    loop = asyncio.get_running_loop()
    from scripts.agent.chain_logger import verify_chain
    from functools import partial

    fn = partial(verify_chain, trace_id, data_dir=_LOCAL_CHAIN)
    return await loop.run_in_executor(_get_cip_executor(), fn)


# ===================================================================
#  硅炁·演化可视化
# ===================================================================


@blocks_router.get("/api/siqqis/evolution/history")
async def siqqis_evolution_history():
    """演化历史：节点成熟度随时间变化"""
    genome = _build_capability_genome()
    eh = evolution_history_metrics_from_genome(genome)
    chain_maturity = eh["chain_maturity"]
    chain_health_scores = eh["chain_health_scores"]
    total_mature = eh["total_mature"]
    total_emerging = eh["total_emerging"]
    total_vision = eh["total_vision"]
    chain_scores = compute_chain_scores_ssot(genome)
    bridge_scores = compute_ui_bridge_scores(genome)

    gov_path = _pick_data("governance", "latest_check.json")
    gov = _safe_read_json(gov_path) if gov_path.exists() else {}
    gov_score = gov.get("governance_score", gov.get("score", 0))

    from siqqis_core.data_service import siqqis_core_data

    try:
        maturity_data = siqqis_core_data.get_latest_711() or {}
    except Exception:
        # SIQQIS_CORE-only 发行包无 PostgreSQL：不允许 500，降级为空快照
        maturity_data = {}
    modules_711 = maturity_data.get("modules", {})

    evolution_events = []
    session_dir = BASE_DIR / "docs" / "_cursor_session"
    if session_dir.exists():
        session_files = sorted(session_dir.glob("*.md"), key=lambda f: f.name, reverse=True)
        for sf in session_files[:7]:
            try:
                for line in sf.read_text(encoding="utf-8").splitlines():
                    if line.startswith("|") and "|" in line[1:] and not line.startswith("|时间"):
                        parts = [p.strip() for p in line.split("|") if p.strip()]
                        if len(parts) >= 3:
                            evolution_events.append(
                                {
                                    "date": sf.stem,
                                    "time": parts[0],
                                    "action": parts[1],
                                    "agent": parts[2] if len(parts) > 2 else "",
                                    "status": parts[3] if len(parts) > 3 else "",
                                }
                            )
            except OSError:
                continue

    if chain_health_scores:
        overall_score = round(sum(chain_health_scores.values()) / len(chain_health_scores), 1)
    else:
        total_nodes = total_mature + total_emerging + total_vision
        overall_score = (
            round((total_mature * 3 + total_emerging * 2 + total_vision) / (total_nodes * 3) * 100, 1)
            if total_nodes
            else 0
        )

    trust_phase = "Phase 1: 生存"
    if overall_score >= 80 and gov_score >= 90:
        trust_phase = "Phase 4: 自治"
    elif overall_score >= 60 and gov_score >= 80:
        trust_phase = "Phase 3: 质量"
    elif overall_score >= 30:
        trust_phase = "Phase 2: 感知"

    return {
        "overall_score": overall_score,
        "trust_phase": trust_phase,
        "governance_score": gov_score,
        "maturity_distribution": {
            "mature": total_mature,
            "emerging": total_emerging,
            "vision": total_vision,
        },
        "chain_maturity": chain_maturity,
        "chain_scores": chain_scores,
        "bridge_scores": bridge_scores,
        "modules_711": (
            {k: {"score": v.get("pct", 0), "rating": v.get("rating", "?")} for k, v in modules_711.items()}
            if isinstance(modules_711, dict)
            else {}
        ),
        "evolution_events": evolution_events[:30],
    }


@blocks_router.get("/api/siqqis/evolution/speed")
async def siqqis_evolution_speed():
    """链路演化速度指标：基于 chain_logs 活跃度"""
    chain_dir = _LOCAL_DATA / "chain_logs"  # ADR-0165
    if not chain_dir.exists():
        return {"chains": {}, "global_velocity": 0}

    agent_chain_map = {
        "lao-gui": "governance",
        "ye-xiao": "dev",
        "nv-yao": "cognitive",
        "di-ting": "trust",
        "hong-yan": "cognitive",
        "chuan-shan-jia": "trust",
        "runtime_gate": "trust",
        "model_router": "intelligence",
        "king_daemon": "governance",
        "pipeline_engine": "business",
    }

    chain_activity: Dict[str, Dict] = defaultdict(
        lambda: {"total": 0, "recent_7d": 0, "success": 0, "avg_duration": 0.0, "durations": []}
    )
    today = date.today()
    seven_days_ago = (today - timedelta(days=7)).isoformat()

    for f in chain_dir.glob("*.jsonl"):
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                e = json.loads(line)
                chain_id = e.get("chain") or agent_chain_map.get(e.get("agent_id", ""), "unknown")
                chain_activity[chain_id]["total"] += 1
                ts = e.get("ts", "")
                if ts[:10] >= seven_days_ago:
                    chain_activity[chain_id]["recent_7d"] += 1
                if e.get("status") == "success":
                    chain_activity[chain_id]["success"] += 1
                dur = e.get("duration_s", 0)
                if dur:
                    chain_activity[chain_id]["durations"].append(dur)
        except (json.JSONDecodeError, OSError):
            continue

    result = {}
    global_total = 0
    global_recent = 0
    for chain_id, data in chain_activity.items():
        durations = data["durations"]
        avg_dur = round(sum(durations) / len(durations), 1) if durations else 0
        success_rate = round(data["success"] / data["total"] * 100, 1) if data["total"] else 0
        velocity = round(data["recent_7d"] / 7, 1)
        result[chain_id] = {
            "total_blocks": data["total"],
            "recent_7d": data["recent_7d"],
            "velocity_per_day": velocity,
            "success_rate": success_rate,
            "avg_duration_s": avg_dur,
        }
        global_total += data["total"]
        global_recent += data["recent_7d"]

    return {
        "chains": result,
        "global_velocity": round(global_recent / 7, 1) if global_recent else 0,
        "global_total": global_total,
    }


# ===================================================================
#  硅炁·WebSocket 实时推送
# ===================================================================


class SiqqisWSManager:
    """Manages WebSocket connections for Siqqis real-time updates."""

    def __init__(self):
        self.connections: List[WebSocket] = []
        self._health_task: Optional[asyncio.Task] = None
        self._event_queue: asyncio.Queue = asyncio.Queue()
        self._last_inspection_keys: set[str] = set()

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.connections.append(ws)
        if self._health_task is None or self._health_task.done():
            self._health_task = asyncio.create_task(self._health_loop())

    def disconnect(self, ws: WebSocket):
        if ws in self.connections:
            self.connections.remove(ws)

    async def broadcast(self, message: dict):
        dead = []
        for ws in self.connections:
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    async def push_event(self, event: dict):
        await self._event_queue.put(event)

    async def _health_loop(self):
        """Push health snapshots every 30 seconds while connections exist."""
        while self.connections:
            try:
                health_map = _compute_node_health()
                summary = {
                    nid: {"health": v["health"], "pulse": v["pulse"], "alert": v["alert"]}
                    for nid, v in health_map.items()
                }
                await self.broadcast(
                    {
                        "type": "health_update",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "nodes": summary,
                    }
                )
                live_payload = build_orrery_live_payload()
                inspections = live_payload.get("inspections") or []
                current_keys = set()
                for item in inspections:
                    event_key = str(item.get("event_key", "") or "")
                    if not event_key:
                        continue
                    current_keys.add(event_key)
                    if event_key not in self._last_inspection_keys:
                        await self.broadcast({"type": "inspection_event", **item})
                self._last_inspection_keys = current_keys
            except Exception:
                pass

            # Drain event queue
            while not self._event_queue.empty():
                try:
                    event = self._event_queue.get_nowait()
                    event_type = str(event.get("type", "") or "block_event")
                    payload = dict(event)
                    payload["type"] = event_type
                    await self.broadcast(payload)
                except asyncio.QueueEmpty:
                    break

            await asyncio.sleep(30)


_ws_manager = SiqqisWSManager()


@blocks_router.websocket("/api/siqqis/ws")
async def siqqis_ws(websocket: WebSocket):
    """WebSocket endpoint for real-time Siqqis updates."""
    await _ws_manager.connect(websocket)
    try:
        # Send initial snapshot immediately
        health_map = _compute_node_health()
        await websocket.send_json(
            {
                "type": "health_snapshot",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "nodes": {
                    nid: {"health": v["health"], "pulse": v["pulse"], "alert": v["alert"]}
                    for nid, v in health_map.items()
                },
            }
        )
        await websocket.send_json(
            {
                "type": "inspection_snapshot",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "inspections": (build_orrery_live_payload().get("inspections") or []),
            }
        )
        # Keep alive: read messages (client can send pings or commands)
        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
                if msg.get("type") == "ping":
                    await websocket.send_json({"type": "pong", "ts": datetime.now(timezone.utc).isoformat()})
                elif msg.get("type") == "request_health":
                    health_map = _compute_node_health()
                    await websocket.send_json(
                        {
                            "type": "health_snapshot",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "nodes": {
                                nid: {"health": v["health"], "pulse": v["pulse"], "alert": v["alert"]}
                                for nid, v in health_map.items()
                            },
                        }
                    )
                    await websocket.send_json(
                        {
                            "type": "inspection_snapshot",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "inspections": (build_orrery_live_payload().get("inspections") or []),
                        }
                    )
            except json.JSONDecodeError:
                pass
    except WebSocketDisconnect:
        _ws_manager.disconnect(websocket)
    except Exception:
        _ws_manager.disconnect(websocket)
