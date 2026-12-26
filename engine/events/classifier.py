"""
事件分类器 — 将外部事件路由到对应智能体收件箱。

Wave 47: 规则表匹配 event_type -> agent_id，匹配则写入 agent_inbox。
Wave 50: 动态加载 config/automation_rules.json，与静态规则合并。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from events.models import Event

logger = logging.getLogger(__name__)

# 静态规则表：event_type 或 source+event_type 组合 -> agent_id
_STATIC_ROUTE_RULES = {
    "github_push": "xie-zhi",
    "github_pr": "zhuo-mu-niao",
    "alert": "zhuo-mu-niao",
}


def _load_automation_rules() -> dict:
    """Wave 50: 动态加载 config/automation_rules.json，返回 event_key -> agent_id 映射。"""
    try:
        root = Path(__file__).resolve().parent.parent
        path = root / "config" / "automation_rules.json"
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return {}
        rules = {}
        for entry in data:
            trigger = entry.get("trigger") or {}
            agent_id = entry.get("agent_id", "").strip()
            if not agent_id:
                continue
            src = trigger.get("source", "")
            t = trigger.get("type", "routing_pattern")
            if t == "routing_pattern" and src:
                rules[src] = agent_id
        return rules
    except Exception as e:
        logger.debug("加载 automation_rules.json 失败: %s", e)
        return {}


def _get_route_rules() -> dict:
    """合并静态规则与 automation_rules.json。"""
    merged = dict(_STATIC_ROUTE_RULES)
    merged.update(_load_automation_rules())
    return merged


def classify_and_route(event: Event) -> None:
    """
    根据事件分类并路由到 agent_inbox。

    规则：github_push -> xie-zhi, github_pr/alert -> zhuo-mu-niao。
    匹配到则调用 agent_inbox_utils.write_message。
    仅处理 SYSTEM_EXTERNAL 类型的外部事件。
    """
    from events.models import EventType

    if event.event_type != EventType.SYSTEM_EXTERNAL:
        return

    event_type_raw = ""
    if event.data:
        event_type_raw = (event.data.get("event_type") or "").strip()
    if not event_type_raw:
        event_type_raw = event.event_type.value

    route_rules = _get_route_rules()
    agent_id = route_rules.get(event_type_raw)
    if not agent_id:
        combined = f"{event.source}:{event_type_raw}"
        agent_id = route_rules.get(combined)
    if not agent_id:
        return

    try:
        from scripts.agent.agent_inbox_utils import write_message

        title = f"外部事件: {event.source} / {event_type_raw}"
        body = event.message or title
        if event.data:
            import json
            body = f"{body}\n\n{json.dumps(event.data, ensure_ascii=False, indent=2)[:300]}"

        write_message(
            source=event.source,
            title=title[:50],
            body=body[:200],
            priority="normal",
            action_required=f"route_agent:{agent_id}",
            dedup_key=f"event_route_{event.source}_{event_type_raw}_{event.event_id}",
        )
        logger.info("[classifier] 事件 %s 已路由到 %s", event_type_raw, agent_id)
    except Exception as e:
        logger.warning("[classifier] 写入 agent_inbox 失败: %s", e)
