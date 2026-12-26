"""
事件查询服务

提供事件聚合统计和查询功能，为仪表盘提供数据支持。
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
import logging

from events.models import Event, EventType, EventLevel, EventFilter
from events.store import EventStore

logger = logging.getLogger(__name__)


@dataclass
class ApiStats:
    """API 调用统计"""
    total_calls: int = 0
    success_count: int = 0
    error_count: int = 0
    timeout_count: int = 0
    total_latency_ms: float = 0
    total_cost_cents: float = 0
    total_tokens: int = 0
    
    @property
    def success_rate(self) -> float:
        """成功率"""
        if self.total_calls == 0:
            return 0
        return self.success_count / self.total_calls
    
    @property
    def avg_latency_ms(self) -> float:
        """平均延迟"""
        if self.success_count == 0:
            return 0
        return self.total_latency_ms / self.success_count
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_calls": self.total_calls,
            "success_count": self.success_count,
            "error_count": self.error_count,
            "timeout_count": self.timeout_count,
            "success_rate": round(self.success_rate, 4),
            "avg_latency_ms": round(self.avg_latency_ms, 2),
            "total_cost_cents": round(self.total_cost_cents, 2),
            "total_tokens": self.total_tokens,
        }


@dataclass
class WorkflowStats:
    """工作流执行统计"""
    total_workflows: int = 0
    completed: int = 0
    failed: int = 0
    cancelled: int = 0
    running: int = 0
    total_duration_ms: float = 0
    
    @property
    def avg_duration_ms(self) -> float:
        """平均执行时间"""
        if self.completed == 0:
            return 0
        return self.total_duration_ms / self.completed
    
    @property
    def success_rate(self) -> float:
        """成功率"""
        finished = self.completed + self.failed
        if finished == 0:
            return 0
        return self.completed / finished
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_workflows": self.total_workflows,
            "completed": self.completed,
            "failed": self.failed,
            "cancelled": self.cancelled,
            "running": self.running,
            "success_rate": round(self.success_rate, 4),
            "avg_duration_ms": round(self.avg_duration_ms, 2),
        }


@dataclass
class CostTrendPoint:
    """成本趋势点"""
    timestamp: datetime
    cost_cents: float = 0
    call_count: int = 0
    tokens: int = 0
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(),
            "cost_cents": round(self.cost_cents, 2),
            "call_count": self.call_count,
            "tokens": self.tokens,
        }


@dataclass
class ReviewStats:
    """审核统计"""
    pending_count: int = 0
    approved_count: int = 0
    rejected_count: int = 0
    modified_count: int = 0
    total_review_time_seconds: float = 0
    completed_reviews: int = 0
    
    @property
    def avg_review_time_seconds(self) -> float:
        """平均审核时间"""
        if self.completed_reviews == 0:
            return 0
        return self.total_review_time_seconds / self.completed_reviews
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "pending_count": self.pending_count,
            "approved_count": self.approved_count,
            "rejected_count": self.rejected_count,
            "modified_count": self.modified_count,
            "avg_review_time_seconds": round(self.avg_review_time_seconds, 2),
            "avg_review_time_hours": round(self.avg_review_time_seconds / 3600, 2),
        }


class EventQueryService:
    """
    事件查询服务
    
    提供事件聚合统计功能，为仪表盘提供数据支持。
    
    Example:
        service = EventQueryService(store)
        
        # 获取 API 统计
        api_stats = service.get_api_stats(
            start_time=datetime.now() - timedelta(hours=24)
        )
        
        # 获取成本趋势
        trend = service.get_cost_trend(
            start_time=datetime.now() - timedelta(days=7),
            interval="day"
        )
    """
    
    def __init__(self, store: EventStore):
        """
        初始化查询服务
        
        Args:
            store: 事件存储
        """
        self.store = store
    
    # === API 统计 ===
    
    def get_api_stats(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        group_by: str = "config_id"  # config_id, provider, service_type
    ) -> Dict[str, ApiStats]:
        """
        获取 API 调用统计
        
        Args:
            start_time: 开始时间
            end_time: 结束时间
            group_by: 分组字段
        
        Returns:
            按分组字段统计的 API 调用数据
        """
        if start_time is None:
            start_time = datetime.now() - timedelta(hours=24)
        if end_time is None:
            end_time = datetime.now()
        
        # 查询 API 相关事件
        filter = EventFilter(
            start_time=start_time,
            end_time=end_time,
            event_types=[
                EventType.API_CALL_START,
                EventType.API_CALL_SUCCESS,
                EventType.API_CALL_ERROR,
                EventType.API_CALL_TIMEOUT,
            ]
        )
        
        events = self.store.query(filter=filter, limit=100000)
        
        # 按分组字段聚合
        stats: Dict[str, ApiStats] = defaultdict(ApiStats)
        
        for event in events:
            # 获取分组键
            if group_by == "config_id":
                key = event.config_id or "unknown"
            elif group_by == "provider":
                key = event.data.get("provider", "unknown")
            elif group_by == "service_type":
                key = event.data.get("service_type", "unknown")
            else:
                key = event.config_id or "unknown"
            
            stat = stats[key]
            
            # 根据事件类型更新统计
            if event.event_type == EventType.API_CALL_SUCCESS:
                stat.total_calls += 1
                stat.success_count += 1
                stat.total_latency_ms += event.data.get("latency_ms", 0)
                stat.total_cost_cents += event.data.get("cost_cents", 0)
                stat.total_tokens += event.data.get("tokens", 0)
            elif event.event_type == EventType.API_CALL_ERROR:
                stat.total_calls += 1
                stat.error_count += 1
            elif event.event_type == EventType.API_CALL_TIMEOUT:
                stat.total_calls += 1
                stat.timeout_count += 1
        
        return dict(stats)
    
    def get_api_stats_summary(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """获取 API 统计摘要"""
        stats_by_config = self.get_api_stats(start_time, end_time, "config_id")
        
        # 汇总
        total_calls = sum(s.total_calls for s in stats_by_config.values())
        total_success = sum(s.success_count for s in stats_by_config.values())
        total_error = sum(s.error_count for s in stats_by_config.values())
        total_cost = sum(s.total_cost_cents for s in stats_by_config.values())
        total_tokens = sum(s.total_tokens for s in stats_by_config.values())
        
        # 计算平均延迟
        total_latency = sum(s.total_latency_ms for s in stats_by_config.values())
        avg_latency = total_latency / total_success if total_success > 0 else 0
        
        return {
            "total_calls": total_calls,
            "success_count": total_success,
            "error_count": total_error,
            "success_rate": round(total_success / total_calls, 4) if total_calls > 0 else 0,
            "avg_latency_ms": round(avg_latency, 2),
            "total_cost_cents": round(total_cost, 2),
            "total_tokens": total_tokens,
            "config_count": len(stats_by_config),
            "by_config": {k: v.to_dict() for k, v in stats_by_config.items()},
        }
    
    # === 工作流统计 ===
    
    def get_workflow_stats(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None
    ) -> WorkflowStats:
        """获取工作流执行统计"""
        if start_time is None:
            start_time = datetime.now() - timedelta(hours=24)
        if end_time is None:
            end_time = datetime.now()
        
        filter = EventFilter(
            start_time=start_time,
            end_time=end_time,
            event_types=[
                EventType.WORKFLOW_START,
                EventType.WORKFLOW_COMPLETE,
                EventType.WORKFLOW_ERROR,
                EventType.WORKFLOW_CANCEL,
            ]
        )
        
        events = self.store.query(filter=filter, limit=100000)
        
        stats = WorkflowStats()
        workflow_starts: Dict[str, datetime] = {}
        
        for event in events:
            workflow_id = event.workflow_id
            
            if event.event_type == EventType.WORKFLOW_START:
                stats.total_workflows += 1
                if workflow_id:
                    workflow_starts[workflow_id] = event.timestamp
            elif event.event_type == EventType.WORKFLOW_COMPLETE:
                stats.completed += 1
                if event.duration_ms:
                    stats.total_duration_ms += event.duration_ms
            elif event.event_type == EventType.WORKFLOW_ERROR:
                stats.failed += 1
            elif event.event_type == EventType.WORKFLOW_CANCEL:
                stats.cancelled += 1
        
        # 计算正在运行的数量
        stats.running = stats.total_workflows - stats.completed - stats.failed - stats.cancelled
        if stats.running < 0:
            stats.running = 0
        
        return stats
    
    # === 成本趋势 ===
    
    def get_cost_trend(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        interval: str = "hour"  # hour, day, week
    ) -> List[CostTrendPoint]:
        """
        获取成本趋势
        
        Args:
            start_time: 开始时间
            end_time: 结束时间
            interval: 聚合间隔 (hour/day/week)
        
        Returns:
            成本趋势数据点列表
        """
        if start_time is None:
            start_time = datetime.now() - timedelta(hours=24)
        if end_time is None:
            end_time = datetime.now()
        
        filter = EventFilter(
            start_time=start_time,
            end_time=end_time,
            event_types=[EventType.API_CALL_SUCCESS, EventType.COST_RECORD]
        )
        
        events = self.store.query(filter=filter, limit=100000)
        
        # 按时间间隔分组
        points: Dict[str, CostTrendPoint] = {}
        
        for event in events:
            # 计算时间桶
            if interval == "hour":
                bucket = event.timestamp.replace(minute=0, second=0, microsecond=0)
            elif interval == "day":
                bucket = event.timestamp.replace(hour=0, minute=0, second=0, microsecond=0)
            elif interval == "week":
                # 取周一
                weekday = event.timestamp.weekday()
                bucket = (event.timestamp - timedelta(days=weekday)).replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
            else:
                bucket = event.timestamp.replace(minute=0, second=0, microsecond=0)
            
            bucket_key = bucket.isoformat()
            
            if bucket_key not in points:
                points[bucket_key] = CostTrendPoint(timestamp=bucket)
            
            point = points[bucket_key]
            point.cost_cents += event.data.get("cost_cents", 0)
            point.call_count += 1
            point.tokens += event.data.get("tokens", 0)
        
        # 排序并返回
        sorted_points = sorted(points.values(), key=lambda p: p.timestamp)
        return sorted_points
    
    # === 审核统计 ===
    
    def get_review_stats(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None
    ) -> ReviewStats:
        """获取审核统计"""
        if start_time is None:
            start_time = datetime.now() - timedelta(hours=24)
        if end_time is None:
            end_time = datetime.now()
        
        filter = EventFilter(
            start_time=start_time,
            end_time=end_time,
            event_types=[
                EventType.REVIEW_REQUEST,
                EventType.REVIEW_START,
                EventType.REVIEW_APPROVE,
                EventType.REVIEW_REJECT,
                EventType.REVIEW_MODIFY,
            ]
        )
        
        events = self.store.query(filter=filter, limit=100000)
        
        stats = ReviewStats()
        review_requests: Dict[str, datetime] = {}
        
        for event in events:
            task_id = event.task_id
            
            if event.event_type == EventType.REVIEW_REQUEST:
                stats.pending_count += 1
                if task_id:
                    review_requests[task_id] = event.timestamp
            elif event.event_type == EventType.REVIEW_APPROVE:
                stats.approved_count += 1
                stats.pending_count -= 1
                stats.completed_reviews += 1
                # 计算审核时间
                if task_id and task_id in review_requests:
                    review_time = (event.timestamp - review_requests[task_id]).total_seconds()
                    stats.total_review_time_seconds += review_time
            elif event.event_type == EventType.REVIEW_REJECT:
                stats.rejected_count += 1
                stats.pending_count -= 1
                stats.completed_reviews += 1
                if task_id and task_id in review_requests:
                    review_time = (event.timestamp - review_requests[task_id]).total_seconds()
                    stats.total_review_time_seconds += review_time
            elif event.event_type == EventType.REVIEW_MODIFY:
                stats.modified_count += 1
                stats.pending_count -= 1
                stats.completed_reviews += 1
        
        # 确保 pending_count 不为负
        if stats.pending_count < 0:
            stats.pending_count = 0
        
        return stats
    
    # === 视频产量统计 ===
    
    def get_production_stats(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """获取内容生产统计"""
        if start_time is None:
            start_time = datetime.now() - timedelta(days=30)
        if end_time is None:
            end_time = datetime.now()
        
        # 查询工作流完成事件
        filter = EventFilter(
            start_time=start_time,
            end_time=end_time,
            event_types=[EventType.WORKFLOW_COMPLETE]
        )
        
        events = self.store.query(filter=filter, limit=100000)
        
        # 按日期统计
        daily_count: Dict[str, int] = defaultdict(int)
        total = 0
        
        for event in events:
            date_str = event.timestamp.strftime("%Y-%m-%d")
            daily_count[date_str] += 1
            total += 1
        
        # 计算周期产量
        now = datetime.now()
        week_ago = now - timedelta(days=7)
        month_ago = now - timedelta(days=30)
        
        week_count = sum(
            1 for e in events
            if e.timestamp >= week_ago
        )
        month_count = sum(
            1 for e in events
            if e.timestamp >= month_ago
        )
        
        # 生成趋势数据
        trend_7d = []
        trend_30d = []
        
        for i in range(7):
            date = (now - timedelta(days=6-i)).strftime("%Y-%m-%d")
            trend_7d.append({
                "date": date,
                "count": daily_count.get(date, 0)
            })
        
        for i in range(30):
            date = (now - timedelta(days=29-i)).strftime("%Y-%m-%d")
            trend_30d.append({
                "date": date,
                "count": daily_count.get(date, 0)
            })
        
        return {
            "total_videos": total,
            "period_videos": {
                "week": week_count,
                "month": month_count
            },
            "trend": {
                "7d": trend_7d,
                "30d": trend_30d
            }
        }
    
    # === 智能体消耗 TOP ===
    
    def get_agent_consumption_top(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        limit: int = 5
    ) -> List[Dict[str, Any]]:
        """获取智能体消耗 TOP 榜"""
        if start_time is None:
            start_time = datetime.now() - timedelta(hours=24)
        if end_time is None:
            end_time = datetime.now()
        
        # 查询节点完成事件
        filter = EventFilter(
            start_time=start_time,
            end_time=end_time,
            event_types=[EventType.NODE_COMPLETE, EventType.API_CALL_SUCCESS]
        )
        
        events = self.store.query(filter=filter, limit=100000)
        
        # 按 agent_name/config_id 聚合
        consumption: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
            "name": "",
            "total_cost": 0,
            "total_tokens": 0,
            "task_count": 0,
        })
        
        for event in events:
            # 获取智能体名称
            agent_name = event.data.get("agent_name") or event.data.get("node_name") or event.node_id
            if not agent_name:
                agent_name = event.config_id or "unknown"
            
            stat = consumption[agent_name]
            stat["name"] = agent_name
            stat["total_cost"] += event.data.get("cost_cents", 0)
            stat["total_tokens"] += event.data.get("tokens", 0)
            stat["task_count"] += 1
        
        # 计算总成本
        total_cost = sum(s["total_cost"] for s in consumption.values())
        
        # 排序并取 TOP
        sorted_agents = sorted(
            consumption.values(),
            key=lambda x: x["total_cost"],
            reverse=True
        )[:limit]
        
        # 添加百分比
        for agent in sorted_agents:
            agent["percentage"] = round(
                agent["total_cost"] / total_cost * 100, 2
            ) if total_cost > 0 else 0
            agent["total_cost"] = round(agent["total_cost"], 2)
        
        return sorted_agents
    
    # === 系统健康统计 ===
    
    def get_error_summary(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        limit: int = 50
    ) -> Dict[str, Any]:
        """获取错误摘要"""
        if start_time is None:
            start_time = datetime.now() - timedelta(hours=24)
        if end_time is None:
            end_time = datetime.now()
        
        filter = EventFilter(
            start_time=start_time,
            end_time=end_time,
            is_error=True
        )
        
        events = self.store.query(filter=filter, limit=limit)
        
        # 按错误类型分组
        by_type: Dict[str, int] = defaultdict(int)
        recent_errors = []
        
        for event in events:
            by_type[event.event_type.value] += 1
            recent_errors.append({
                "event_id": event.event_id,
                "timestamp": event.timestamp.isoformat(),
                "event_type": event.event_type.value,
                "message": event.message,
                "source": event.source,
                "config_id": event.config_id,
                "workflow_id": event.workflow_id,
            })
        
        return {
            "total_errors": len(events),
            "by_type": dict(by_type),
            "recent_errors": recent_errors[:20],  # 最近 20 条
        }
    
    # === 仪表盘综合数据 ===
    
    def get_dashboard_data(self) -> Dict[str, Any]:
        """
        获取仪表盘综合数据
        
        一次性获取所有仪表盘需要的数据。
        """
        now = datetime.now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = today_start - timedelta(days=7)
        
        return {
            "api_stats": {
                "today": self.get_api_stats_summary(today_start, now),
                "week": self.get_api_stats_summary(week_start, now),
            },
            "workflow_stats": {
                "today": self.get_workflow_stats(today_start, now).to_dict(),
                "week": self.get_workflow_stats(week_start, now).to_dict(),
            },
            "production_stats": self.get_production_stats(),
            "review_stats": self.get_review_stats(today_start, now).to_dict(),
            "cost_trend_24h": [p.to_dict() for p in self.get_cost_trend(
                now - timedelta(hours=24), now, "hour"
            )],
            "agent_top": self.get_agent_consumption_top(today_start, now),
            "error_summary": self.get_error_summary(today_start, now),
            "generated_at": now.isoformat(),
        }
