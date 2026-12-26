"""
事件系统 API 端点

提供 REST API 和 SSE 实时流端点。
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Query, HTTPException, Request, Header
from fastapi.responses import StreamingResponse, HTMLResponse
import asyncio
import hashlib
import hmac
import json
import logging

from events.collector import get_collector
from events.models import EventType, EventLevel, EventFilter
from events.query import EventQueryService

logger = logging.getLogger(__name__)


def _parse_iso(s: str) -> datetime:
    """Parse ISO 8601 string, normalising to naive-UTC for internal comparison."""
    s = s.replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt

router = APIRouter(
    prefix="/api/events", 
    tags=["events"],
    responses={
        500: {"description": "服务器内部错误"},
        503: {"description": "服务不可用"}
    }
)


# ADR-0022 Phase B Sprint 2 · A 类声明
__siqqis_core_manifest__ = {'dimension': 'perception',
 'capabilities': [{'id': 'events_bus_query_api',
                   'type': 'router',
                   'tier': 'core',
                   'health_probe': {'method': 'file_exists', 'target': 'events/endpoints.py'},
                   'upstream': ['events/collector.py',
                                'events/store.py',
                                'events/query.py',
                                'events/models.py',
                                'events/emitter.py'],
                   'downstream': ['/api/events/query',
                                  '/api/events/recent',
                                  '/api/events/stats/api',
                                  '/api/events/stats/workflow',
                                  '/api/events/stats/cost-trend',
                                  '/api/events/stats/production',
                                  '/api/events/log',
                                  '/api/events/stream',
                                  '/api/events/{event_id}',
                                  '/api/events/batch/query',
                                  '/api/events/types',
                                  '/api/events/levels',
                                  '/api/events/export',
                                  '/api/events/purge',
                                  '/api/events/health',
                                  '/api/events/subscribers',
                                  '/api/events/metrics'],
                   'observability_surface': {'siqqis_panel': '/settings/dashboard',
                                             'api_endpoint': '/api/events/stats/api',
                                             'rationale_if_none': None},
                   'adr_trace': ['ADR-0022'],
                   'sop_ref': 'docs/sop/DASHBOARD_SOP.md',
                   'notes': '事件总线查询 API · query/recent/stats/trend/production/log/stream · dashboard 和 cost 观测共享'}]}



def get_query_service() -> EventQueryService:
    """获取查询服务"""
    collector = get_collector()
    return EventQueryService(collector.store)


# === 事件查询端点 ===

# 前端分类到后端 EventType 的映射（B1 参数兼容）
_FRONTEND_EVENT_TYPE_MAP = {
    "llm_call": [
        EventType.API_CALL_START, EventType.API_CALL_SUCCESS,
        EventType.API_CALL_ERROR, EventType.API_CALL_TIMEOUT, EventType.API_CALL_RETRY,
    ],
    "pipeline": [
        EventType.WORKFLOW_START, EventType.WORKFLOW_COMPLETE, EventType.WORKFLOW_ERROR,
        EventType.PIPELINE_START, EventType.PIPELINE_COMPLETE, EventType.PIPELINE_ERROR,
    ],
    "system": [
        EventType.SYSTEM_START, EventType.SYSTEM_SHUTDOWN, EventType.SYSTEM_ERROR,
        EventType.SYSTEM_HEALTH, EventType.SYSTEM_WARN,
    ],
}


def _resolve_event_types(raw: Optional[str]) -> Optional[List[EventType]]:
    """解析 event_types/event_type 参数，支持前端分类映射"""
    if not raw or not raw.strip():
        return None
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        return None
    result: List[EventType] = []
    for p in parts:
        mapped = _FRONTEND_EVENT_TYPE_MAP.get(p.lower())
        if mapped:
            result.extend(mapped)
        else:
            try:
                result.append(EventType(p))
            except ValueError:
                pass  # 忽略无效枚举值
    return list(dict.fromkeys(result)) if result else None  # 去重保序


def _resolve_levels(raw: Optional[str]) -> Optional[List[EventLevel]]:
    """解析 levels/level 参数，兼容 warning -> warn"""
    if not raw or not raw.strip():
        return None
    parts = [p.strip().lower() for p in raw.split(",") if p.strip()]
    if not parts:
        return None
    result: List[EventLevel] = []
    for p in parts:
        if p == "warning":
            p = "warn"
        try:
            result.append(EventLevel(p))
        except ValueError:
            pass
    return list(dict.fromkeys(result)) if result else None


@router.get(
    "/query",
    summary="查询事件",
    description="根据多种条件查询事件记录",
    response_description="包含事件列表、数量和过滤条件的对象"
)
async def query_events(
    # 后端标准参数
    start: Optional[str] = Query(None, description="开始时间（ISO 8601 格式），默认 24 小时前"),
    end: Optional[str] = Query(None, description="结束时间（ISO 8601 格式），默认当前时间"),
    event_types: Optional[str] = Query(None, description="事件类型筛选，逗号分隔（如：api_call,api_error）"),
    levels: Optional[str] = Query(None, description="事件级别筛选，逗号分隔（如：info,warn,error）"),
    workflow_id: Optional[str] = Query(None, description="工作流 ID 筛选"),
    execution_id: Optional[str] = Query(None, description="执行 ID 筛选"),
    task_id: Optional[str] = Query(None, description="任务 ID 筛选"),
    config_id: Optional[str] = Query(None, description="API 配置 ID 筛选"),
    user_id: Optional[str] = Query(None, description="行为者用户 ID（与 Event.user_id 对齐）"),
    center: Optional[str] = Query(None, description="业务中心/分区（与 Event.center 或 metadata.center 对齐）"),
    is_error: Optional[bool] = Query(None, description="是否只查询错误事件"),
    limit: int = Query(100, ge=1, le=1000, description="返回记录数（1-1000）"),
    # B1 兼容参数：前端 since/event_type/level/page/page_size/keyword
    since: Optional[str] = Query(None, description="兼容：同 start"),
    event_type: Optional[str] = Query(None, description="兼容：同 event_types，支持 llm_call/pipeline/error/system"),
    level: Optional[str] = Query(None, description="兼容：同 levels"),
    page: Optional[int] = Query(1, ge=1, description="兼容：页码"),
    page_size: Optional[int] = Query(50, ge=1, le=200, description="兼容：每页条数"),
    keyword: Optional[str] = Query(None, description="关键词搜索（message/data）"),
):
    """
    根据多种条件查询事件记录。
    
    **事件类型**: api_call, api_success, api_error, workflow_start, workflow_complete,
    或前端分类 llm_call/pipeline/error/system
    
    **事件级别**: debug, info, warn, error, critical（兼容 warning->warn）
    
    **B1 兼容**: since=start, event_type=event_types, level=levels, page+page_size 分页
    """
    try:
        # B1 参数兼容：since->start, event_type->event_types, level->levels
        _start = start or since
        _types_raw = event_types or event_type
        _levels_raw = levels or level
        _limit = page_size if (page is not None and page_size is not None) else limit
        _page = page or 1
        _page_size = page_size or _limit
        _offset = (_page - 1) * _page_size

        # 前端 event_type=error 表示只查错误
        _is_error = is_error
        if _types_raw and "error" in [p.strip().lower() for p in _types_raw.split(",")]:
            _is_error = True

        # 解析时间
        start_time = _parse_iso(_start) if _start else datetime.now() - timedelta(hours=24)
        end_time = _parse_iso(end) if end else datetime.now()

        # 解析事件类型（支持前端分类映射）
        parsed_event_types = _resolve_event_types(_types_raw)
        if _is_error and not parsed_event_types:
            parsed_event_types = None  # is_error 已覆盖

        # 解析事件级别
        parsed_levels = _resolve_levels(_levels_raw)

        # 创建过滤器
        ev_filter = EventFilter(
            start_time=start_time,
            end_time=end_time,
            event_types=parsed_event_types,
            levels=parsed_levels,
            workflow_id=workflow_id,
            execution_id=execution_id,
            task_id=task_id,
            config_id=config_id,
            user_id=user_id,
            center=center,
            is_error=_is_error,
        )

        # 查询：offset+limit 分页
        collector = get_collector()
        # 有关键词时需多取一些再过滤，再分页
        fetch_limit = max(_offset + _page_size, 500) if (keyword and keyword.strip()) else _page_size
        fetch_offset = 0 if (keyword and keyword.strip()) else _offset
        events = collector.store.query(
            filter=ev_filter, limit=fetch_limit, offset=fetch_offset
        )

        # 关键词过滤（message/data 包含 keyword）
        if keyword and keyword.strip():
            kw = keyword.strip().lower()
            events = [
                e for e in events
                if kw in (e.message or "").lower()
                or kw in json.dumps(e.data or {}, ensure_ascii=False).lower()
            ]
            events = events[_offset : _offset + _page_size]

        # 无 keyword 时 store 已处理分页，此处仅做安全截断
        elif len(events) > _page_size:
            events = events[:_page_size]

        # 总数：无 keyword 时用 store.count，有关键词时无法精确计算
        total_count = None
        if not (keyword and keyword.strip()):
            total_count = collector.store.count(
                start_time=start_time, end_time=end_time, filter=ev_filter
            )

        return {
            "events": [e.to_dict() for e in events],
            "count": len(events),
            "total": total_count,
            "filter": {
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "event_types": [t.value for t in parsed_event_types] if parsed_event_types else None,
                "levels": [l.value for l in parsed_levels] if parsed_levels else None,
                "user_id": user_id,
                "center": center,
                "execution_id": execution_id,
            },
        }
    except Exception as e:
        logger.error(f"Query events error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/recent")
async def get_recent_events(
    limit: int = Query(50, ge=1, le=200),
    event_types: Optional[str] = Query(None),
):
    """获取最近事件"""
    try:
        collector = get_collector()
        
        if collector.stream:
            events = collector.stream.get_recent(limit)
        else:
            filter = EventFilter()
            if event_types:
                filter.event_types = [EventType(t.strip()) for t in event_types.split(",")]
            events = collector.store.query(filter=filter, limit=limit)
        
        # 按时间倒序
        events = sorted(events, key=lambda e: e.timestamp, reverse=True)
        
        return {
            "events": [e.to_dict() for e in events[:limit]],
            "count": len(events),
        }
    except Exception as e:
        logger.error(f"Get recent events error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# === 统计端点 ===

@router.get("/stats/api")
async def get_api_stats(
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
    group_by: str = Query("config_id", description="分组字段: config_id, provider"),
):
    """获取 API 调用统计"""
    try:
        start_time = _parse_iso(start) if start else None
        end_time = _parse_iso(end) if end else None
        
        service = get_query_service()
        stats = service.get_api_stats(start_time, end_time, group_by)
        
        return {
            "stats": {k: v.to_dict() for k, v in stats.items()},
            "summary": service.get_api_stats_summary(start_time, end_time),
        }
    except Exception as e:
        logger.error(f"Get API stats error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/stats/workflow")
async def get_workflow_stats(
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
):
    """获取工作流统计"""
    try:
        start_time = _parse_iso(start) if start else None
        end_time = _parse_iso(end) if end else None
        
        service = get_query_service()
        stats = service.get_workflow_stats(start_time, end_time)
        
        return stats.to_dict()
    except Exception as e:
        logger.error(f"Get workflow stats error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/stats/cost-trend")
async def get_cost_trend(
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
    interval: str = Query("hour", description="聚合间隔: hour, day, week"),
):
    """获取成本趋势"""
    try:
        start_time = _parse_iso(start) if start else None
        end_time = _parse_iso(end) if end else None
        
        service = get_query_service()
        trend = service.get_cost_trend(start_time, end_time, interval)
        
        return {
            "trend": [p.to_dict() for p in trend],
            "interval": interval,
        }
    except Exception as e:
        logger.error(f"Get cost trend error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/stats/production")
async def get_production_stats(
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
):
    """获取内容生产统计"""
    try:
        start_time = _parse_iso(start) if start else None
        end_time = _parse_iso(end) if end else None
        
        service = get_query_service()
        return service.get_production_stats(start_time, end_time)
    except Exception as e:
        logger.error(f"Get production stats error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/stats/review")
async def get_review_stats(
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
):
    """获取审核统计"""
    try:
        start_time = _parse_iso(start) if start else None
        end_time = _parse_iso(end) if end else None
        
        service = get_query_service()
        stats = service.get_review_stats(start_time, end_time)
        
        return stats.to_dict()
    except Exception as e:
        logger.error(f"Get review stats error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/stats/agent-top")
async def get_agent_top(
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
    limit: int = Query(5, ge=1, le=20),
):
    """获取智能体消耗 TOP"""
    try:
        start_time = _parse_iso(start) if start else None
        end_time = _parse_iso(end) if end else None
        
        service = get_query_service()
        return {
            "agents": service.get_agent_consumption_top(start_time, end_time, limit)
        }
    except Exception as e:
        logger.error(f"Get agent top error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/stats/errors")
async def get_error_summary(
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
    limit: int = Query(50),
):
    """获取错误摘要"""
    try:
        start_time = _parse_iso(start) if start else None
        end_time = _parse_iso(end) if end else None
        
        service = get_query_service()
        return service.get_error_summary(start_time, end_time, limit)
    except Exception as e:
        logger.error(f"Get error summary error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# === 仪表盘综合数据 ===

@router.get(
    "/dashboard",
    summary="获取仪表盘综合数据",
    description="一次性获取仪表盘所需的所有数据，包括 API 统计、工作流统计、生产统计等",
    response_description="包含所有仪表盘数据的综合对象"
)
async def get_dashboard_data():
    """
    获取仪表盘综合数据。
    
    **返回内容**:
    - **api_stats**: API 调用统计和趋势
    - **workflow_stats**: 工作流执行统计
    - **production_stats**: 内容生产统计
    - **review_stats**: 审核统计
    - **agent_top**: 智能体消耗排行
    - **recent_events**: 近期事件
    - **system_health**: 系统健康状态
    """
    try:
        service = get_query_service()
        return service.get_dashboard_data()
    except Exception as e:
        logger.error(f"Get dashboard data error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# === 实时流端点 ===

@router.get(
    "/stream",
    summary="实时事件流",
    description="订阅实时事件流（Server-Sent Events），用于实时监控",
    response_description="SSE 格式的实时事件流"
)
async def event_stream(
    event_types: Optional[str] = Query(None, description="事件类型过滤，逗号分隔（如：api_call,api_error）"),
):
    """
    实时事件流（SSE）。
    
    **响应格式**: `text/event-stream`
    
    **SSE 消息格式**:
    ```
    id: {event_id}
    event: {event_type}
    data: {JSON 格式的事件数据}
    ```
    
    **前端订阅示例**:
    ```javascript
    const source = new EventSource('/api/events/stream');
    source.onmessage = (e) => console.log(JSON.parse(e.data));
    ```
    """
    collector = get_collector()
    
    if not collector.stream:
        raise HTTPException(status_code=503, detail="Event stream not enabled")
    
    # 解析过滤器
    filter = None
    if event_types:
        filter = EventFilter(
            event_types=[EventType(t.strip()) for t in event_types.split(",")]
        )
    
    async def generate():
        try:
            async for event in collector.stream.subscribe(filter=filter):
                # SSE 格式
                yield f"id: {event.event_id}\n"
                yield f"event: {event.event_type.value}\n"
                yield f"data: {event.to_json()}\n\n"
        except asyncio.CancelledError:
            pass
    
    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )


# === 调度台等前端埋点：POST /log ===

@router.post("/log")
async def log_event(body: dict):
    """
    接收前端或服务端上报的离散事件，用于调度台等原子化埋点。
    请求体: { "event_type": str, "message"?: str, "event_data"?: dict }
    event_type 建议: dispatch.task.allowed | dispatch.task.rejected | dispatch.rule.selected | dispatch.execution.start
    或 EventType 中其它枚举值。若为调度相关且 EventType 已定义则使用，否则以 event_data 形式写入。
    """
    from events.models import EventType
    try:
        event_type_str = (body.get("event_type") or "user.action").strip()
        message = body.get("message") or event_type_str
        event_data = body.get("event_data") or {}
        task_id = body.get("task_id") or event_data.get("task_id")
        workflow_id = body.get("workflow_id") or event_data.get("workflow_id")
        dispatch_rule_id = event_data.get("dispatch_rule_id")

        et = None
        for e in EventType:
            if e.value == event_type_str:
                et = e
                break
        if et is None and event_type_str.startswith("dispatch."):
            if "allowed" in event_type_str:
                et = EventType.DISPATCH_TASK_ALLOWED
            elif "rejected" in event_type_str:
                et = EventType.DISPATCH_TASK_REJECTED
            elif "rule" in event_type_str:
                et = EventType.DISPATCH_RULE_SELECTED
            elif "execution" in event_type_str or "start" in event_type_str:
                et = EventType.DISPATCH_EXECUTION_START
        if et is None:
            et = EventType.USER_ACTION

        data = {**event_data}
        if task_id is not None:
            data["task_id"] = task_id
        if workflow_id is not None:
            data["workflow_id"] = workflow_id
        if dispatch_rule_id is not None:
            data["dispatch_rule_id"] = dispatch_rule_id

        extra = {}
        if task_id is not None:
            extra["task_id"] = task_id
        if workflow_id is not None:
            extra["workflow_id"] = workflow_id
        for k in ("config_id", "source"):
            if body.get(k) is not None:
                extra[k] = body[k]

        collector = get_collector()
        collector.emit(et, message=message, data=data, **extra)
        return {"ok": True}
    except Exception as e:
        logger.warning(f"POST /api/events/log: {e}")
        return {"ok": False, "error": str(e)}


# === Webhook 外部事件接收（Wave 47）===

_WEBHOOK_SECRETS_PATH = Path(__file__).resolve().parent.parent / "config" / "webhook_secrets.json"


def _load_webhook_secrets() -> Dict[str, str]:
    """加载 webhook HMAC 密钥配置。"""
    if not _WEBHOOK_SECRETS_PATH.exists():
        return {}
    try:
        with open(_WEBHOOK_SECRETS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _verify_webhook_signature(payload_bytes: bytes, signature: str, secret: str) -> bool:
    """HMAC-SHA256 验证 payload 完整性。支持 sha256=<hex> 或纯 hex 格式。"""
    expected_hex = hmac.new(
        secret.encode("utf-8"),
        payload_bytes,
        hashlib.sha256
    ).hexdigest()
    expected_with_prefix = f"sha256={expected_hex}"
    return hmac.compare_digest(expected_with_prefix, signature) or hmac.compare_digest(expected_hex, signature)


@router.post(
    "/webhook/ingest",
    summary="Webhook 外部事件接收",
    description="接收外部系统推送的事件，支持 HMAC-SHA256 签名验证",
)
async def webhook_ingest(
    request: Request,
    x_signature_256: Optional[str] = Header(None, alias="X-Signature-256"),
):
    """
    外部事件 Webhook 接收端点。

    **请求体**: `{ "source": str, "event_type": str, "payload": dict, "signature"?: str }`
    - source: 来源标识（如 github、alert）
    - event_type: 事件类型（如 github_push、github_pr、alert）
    - payload: 事件详细数据
    - signature: 可选，请求头 X-Signature-256 优先

    **签名验证**: 若 source 在 config/webhook_secrets.json 中配置了 secret，
    且请求头 X-Signature-256 存在，则用 HMAC-SHA256 验证 payload 完整性。
    未配置 secret 的 source 不要求签名。
    """
    try:
        body = await request.body()
        data = json.loads(body) if body else {}
        source = (data.get("source") or "").strip()
        event_type_raw = (data.get("event_type") or "unknown").strip()
        payload = data.get("payload")
        if payload is None:
            payload = {k: v for k, v in data.items() if k not in ("source", "event_type", "signature")}

        if not source:
            raise HTTPException(status_code=400, detail="source 必填")

        secrets = _load_webhook_secrets()
        secret = secrets.get(source)
        sig = x_signature_256 or data.get("signature")

        if secret and sig:
            if not _verify_webhook_signature(body, sig, secret):
                raise HTTPException(status_code=403, detail="签名验证失败")

        collector = get_collector()
        collector.emit(
            EventType.SYSTEM_EXTERNAL,
            message=f"外部事件: {source} / {event_type_raw}",
            source=source,
            data={
                "event_type": event_type_raw,
                "payload": payload,
            },
        )
        return {"ok": True, "source": source, "event_type": event_type_raw}
    except HTTPException:
        raise
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"无效 JSON: {e}")
    except Exception as e:
        logger.error(f"Webhook ingest error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# === 系统状态 ===

@router.get("/status")
async def get_system_status():
    """
    获取事件系统状态（B2 扁平结构）。

    前端期望顶层: total_events, today_events, error_events, file_count, earliest_record。
    保留 stats 以兼容旧消费方。
    """
    try:
        collector = get_collector()
        stats = collector.get_stats()
        store_stats = stats.get("store") or {}

        # 今日事件数：从 store 查询今日范围（naive UTC 与 store 一致）
        today_count = 0
        try:
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            today_end = now
            today_count = collector.store.count(
                start_time=today_start,
                end_time=today_end,
            )
        except Exception:
            pass

        by_level = stats.get("by_level") or {}
        error_count = by_level.get("error", 0) + by_level.get("critical", 0)

        return {
            "status": "healthy",
            # B2 扁平顶层字段（前端直接取用）
            "total_events": stats.get("total_emitted", 0),
            "today_events": today_count,
            "error_events": error_count,
            "file_count": store_stats.get("file_count", 0),
            "earliest_record": store_stats.get("earliest"),
            "by_level": by_level,
            "by_type": stats.get("by_type") or {},
            # 保留原始 stats 以兼容
            "stats": stats,
        }
    except Exception as e:
        logger.error(f"Get system status error: {e}")
        return {
            "status": "unhealthy",
            "error": str(e),
            "total_events": 0,
            "today_events": 0,
            "error_events": 0,
            "file_count": 0,
            "earliest_record": None,
            "by_level": {},
            "by_type": {},
        }


# === 事件导出 ===

@router.get("/export")
async def export_events(
    format: str = Query("json", description="导出格式: json 或 csv"),
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
    since: Optional[str] = Query(None, description="兼容：同 start"),
    limit: int = Query(1000, ge=1, le=10000),
):
    """导出事件数据（B1: since 兼容 start）"""
    try:
        _start = start or since
        start_dt = _parse_iso(_start) if _start else datetime.now() - timedelta(days=7)
        end_dt = _parse_iso(end) if end else datetime.now()
        ev_filter = EventFilter(start_time=start_dt, end_time=end_dt)
        collector = get_collector()
        events = collector.store.query(filter=ev_filter, limit=limit)
        items = [e.to_dict() for e in events]

        if format == "csv":
            import csv, io
            output = io.StringIO()
            if items:
                writer = csv.DictWriter(output, fieldnames=list(items[0].keys()))
                writer.writeheader()
                writer.writerows(items)
            from starlette.responses import Response
            return Response(
                content=output.getvalue(),
                media_type="text/csv",
                headers={"Content-Disposition": "attachment; filename=events_export.csv"}
            )
        return {"events": items, "total": len(items)}
    except Exception as e:
        logger.error(f"Export events error: {e}")
        return {"events": [], "error": str(e)}


@router.post("/clear")
async def clear_events():
    """清空事件数据（危险操作）"""
    try:
        collector = get_collector()
        if hasattr(collector, 'clear'):
            collector.clear()
        elif hasattr(collector, 'store') and hasattr(collector.store, 'clear'):
            collector.store.clear()
        return {"ok": True, "message": "事件日志已清空"}
    except Exception as e:
        logger.error(f"Clear events error: {e}")
        return {"ok": False, "error": str(e)}


# === 仪表盘 HTML 页面 ===

@router.get("/dashboard/view", response_class=HTMLResponse)
async def dashboard_view():
    """事件监控仪表盘 HTML 页面"""
    html = """
<!DOCTYPE html>
<html>
<head>
    <title>OneTake VACE - 事件监控</title>
    <meta charset="utf-8">
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { 
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #0f172a; color: #e2e8f0; padding: 20px;
        }
        .header { 
            display: flex; justify-content: space-between; align-items: center;
            margin-bottom: 20px; padding-bottom: 15px; border-bottom: 1px solid #334155;
        }
        .header h1 { font-size: 24px; color: #60a5fa; }
        .status { display: flex; align-items: center; gap: 8px; }
        .status-dot { width: 10px; height: 10px; border-radius: 50%; background: #22c55e; }
        .status-dot.error { background: #ef4444; }
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 15px; margin-bottom: 20px; }
        .card { 
            background: #1e293b; border-radius: 8px; padding: 15px;
            border: 1px solid #334155;
        }
        .card-title { font-size: 12px; color: #94a3b8; text-transform: uppercase; margin-bottom: 8px; }
        .card-value { font-size: 28px; font-weight: bold; color: #f8fafc; }
        .card-change { font-size: 12px; margin-top: 5px; }
        .card-change.up { color: #22c55e; }
        .card-change.down { color: #ef4444; }
        .events-container { 
            background: #1e293b; border-radius: 8px; 
            border: 1px solid #334155; overflow: hidden;
        }
        .events-header { 
            padding: 15px; background: #0f172a; 
            display: flex; justify-content: space-between; align-items: center;
        }
        .events-header h3 { font-size: 14px; color: #94a3b8; }
        .events-list { max-height: 400px; overflow-y: auto; }
        .event-item { 
            padding: 12px 15px; border-bottom: 1px solid #334155;
            display: flex; gap: 15px; align-items: flex-start;
            transition: background 0.15s;
        }
        .event-item:hover { background: #334155; }
        .event-time { font-size: 11px; color: #64748b; min-width: 80px; }
        .event-type { 
            font-size: 11px; padding: 2px 8px; border-radius: 4px;
            background: #3b82f6; color: white; min-width: 100px; text-align: center;
        }
        .event-type.error { background: #ef4444; }
        .event-type.warn { background: #f59e0b; }
        .event-type.success { background: #22c55e; }
        .event-message { font-size: 13px; flex: 1; color: #cbd5e1; }
        .event-source { font-size: 11px; color: #64748b; }
    </style>
</head>
<body>
    <div class="header">
        <h1>🔍 事件监控仪表盘</h1>
        <div class="status">
            <div class="status-dot" id="statusDot"></div>
            <span id="statusText">连接中...</span>
        </div>
    </div>
    
    <div class="grid" id="statsGrid">
        <div class="card">
            <div class="card-title">今日事件总数</div>
            <div class="card-value" id="totalEvents">-</div>
        </div>
        <div class="card">
            <div class="card-title">API 调用</div>
            <div class="card-value" id="apiCalls">-</div>
        </div>
        <div class="card">
            <div class="card-title">成功率</div>
            <div class="card-value" id="successRate">-</div>
        </div>
        <div class="card">
            <div class="card-title">错误数</div>
            <div class="card-value" id="errorCount">-</div>
        </div>
    </div>
    
    <div class="events-container">
        <div class="events-header">
            <h3>📋 实时事件流</h3>
            <span id="eventCount">0 事件</span>
        </div>
        <div class="events-list" id="eventsList"></div>
    </div>
    
    <script>
        let eventSource = null;
        let eventCount = 0;
        
        function connectStream() {
            eventSource = new EventSource('/api/events/stream');
            
            eventSource.onopen = () => {
                document.getElementById('statusDot').classList.remove('error');
                document.getElementById('statusText').textContent = '已连接';
            };
            
            eventSource.onerror = () => {
                document.getElementById('statusDot').classList.add('error');
                document.getElementById('statusText').textContent = '连接断开';
                setTimeout(connectStream, 3000);
            };
            
            eventSource.onmessage = (e) => {
                const event = JSON.parse(e.data);
                addEvent(event);
                eventCount++;
                document.getElementById('eventCount').textContent = eventCount + ' 事件';
            };
        }
        
        function addEvent(event) {
            const list = document.getElementById('eventsList');
            const item = document.createElement('div');
            item.className = 'event-item';
            
            let typeClass = '';
            if (event.level === 'error' || event.level === 'critical') typeClass = 'error';
            else if (event.level === 'warn') typeClass = 'warn';
            else if (event.event_type.includes('success') || event.event_type.includes('complete')) typeClass = 'success';
            
            const time = new Date(event.timestamp).toLocaleTimeString();
            
            item.innerHTML = `
                <span class="event-time">${time}</span>
                <span class="event-type ${typeClass}">${event.event_type}</span>
                <span class="event-message">${event.message}</span>
                <span class="event-source">${event.source}</span>
            `;
            
            list.insertBefore(item, list.firstChild);
            
            // 限制显示数量
            while (list.children.length > 100) {
                list.removeChild(list.lastChild);
            }
        }
        
        async function loadStats() {
            try {
                const response = await fetch('/api/events/dashboard');
                const data = await response.json();
                
                const apiStats = data.api_stats?.today || {};
                document.getElementById('totalEvents').textContent = apiStats.total_calls || 0;
                document.getElementById('apiCalls').textContent = apiStats.total_calls || 0;
                document.getElementById('successRate').textContent = 
                    ((apiStats.success_rate || 0) * 100).toFixed(1) + '%';
                document.getElementById('errorCount').textContent = apiStats.error_count || 0;
            } catch (e) {
                console.error('Failed to load stats:', e);
            }
        }
        
        // 初始化
        connectStream();
        loadStats();
        setInterval(loadStats, 30000); // 每30秒刷新统计
    </script>
</body>
</html>
    """
    return HTMLResponse(content=html)
