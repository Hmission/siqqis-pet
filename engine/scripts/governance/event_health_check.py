"""
PATROL-8: 事件系统健康巡检脚本。

检查：(1) 事件日志文件大小（>100MB 告警），(2) 最近 1h 事件数，(3) 错误率。
异常时写 agent_inbox（source="patrol_event_health"）。
供 daemon/patrol.py 通过 subprocess 调用。
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def main() -> int:
    try:
        from events.collector import get_collector
        from events.models import EventFilter, EventLevel

        collector = get_collector()
        store = collector.store
        storage_path = Path(store.storage_path)

        # (1) 事件日志文件大小
        files = list(storage_path.glob("*.jsonl"))
        total_size = sum(f.stat().st_size for f in files)
        size_mb = total_size / (1024 * 1024)

        # (2)(3) 最近 1h 事件数与错误率
        now = datetime.now()
        one_hour_ago = now - timedelta(hours=1)
        ev_filter = EventFilter(start_time=one_hour_ago, end_time=now)
        recent = store.query(filter=ev_filter, limit=10000)
        recent_count = len(recent)
        recent_errors = sum(1 for e in recent if e.level in (EventLevel.ERROR, EventLevel.CRITICAL))
        error_rate = recent_errors / recent_count if recent_count > 0 else 0

        alerts = []
        if size_mb > 100:
            alerts.append(f"事件日志文件总大小 {size_mb:.1f}MB > 100MB")
        if recent_count == 0:
            # 【判据改型（ADR-0379）】零事件不等于不健康：夜间/空闲时段本就没事发生。
            # 旧写法把这件事当 important 异常每 2h 刷一次，累计 85 条同类告警冲进大王
            # 收件箱，而真正要报的是「整条链一个事件都没存过」= 采集器根本没接上。
            # 所以：整库为空（0 文件）开一次牌并指向日志侧复核；单纯 1h 静默不再报警。
            if not files:
                alerts.append(
                    f"事件库从未落盘任何文件（目录 {storage_path} 下 0 个 *.jsonl）"
                    "→ 采集器无生产者或未接线；拿日志侧复核，不当『近 1h 不健康』报"
                )
        elif error_rate >= 0.05:
            alerts.append(f"近 1h 错误率 {error_rate*100:.1f}% >= 5%")

        if not alerts:
            return 0

        from scripts.agent.agent_inbox_utils import write_message

        body = "; ".join(alerts)
        write_message(
            source="patrol_event_health",
            title="事件系统健康巡检异常",
            body=body[:200],
            priority="important",
            action_required="event_health_review",
            dedup_key="patrol_event_health_alert",
        )
        return 1
    except Exception as e:
        try:
            from scripts.agent.agent_inbox_utils import write_message

            write_message(
                source="patrol_event_health",
                title="事件系统健康巡检脚本异常",
                body=str(e)[:200],
                priority="important",
                dedup_key="patrol_event_health_script_error",
            )
        except Exception:
            pass
        return 2


if __name__ == "__main__":
    sys.exit(main())
