# D-FORMAT:v1
"""跨会话桥接摘要：消费 ``data/session_context/bridge.json``（由脚本生成）。"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

logger = logging.getLogger("king_console.session_context_bridge")

ROOT = Path(__file__).resolve().parent.parent
BRIDGE_FILE = ROOT / "data" / "session_context" / "bridge.json"
# 超过该秒数则不再注入，避免陈旧摘要污染新任务
DEFAULT_MAX_AGE_SEC = 129600  # 36h


def load_session_bridge_text(*, max_age_sec: int = DEFAULT_MAX_AGE_SEC) -> str:
    """返回可拼入 system prompt 的桥接文本；无文件或过期则空串。"""
    try:
        if not BRIDGE_FILE.exists():
            return ""
        raw = json.loads(BRIDGE_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return ""
        ts = raw.get("generated_at") or raw.get("ts") or ""
        text = (raw.get("text") or "").strip()
        if not text:
            return ""
        if isinstance(ts, str) and ts:
            try:
                from datetime import datetime, timezone

                s = ts.replace("Z", "+00:00") if ts.endswith("Z") else ts
                dt = datetime.fromisoformat(s)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                age = time.time() - dt.timestamp()
                if age > max_age_sec:
                    return ""
            except Exception:
                pass
        return f"[跨会话桥接]\n{text}"
    except Exception as e:
        logger.debug("session bridge 读取跳过: %s", e)
    return ""
