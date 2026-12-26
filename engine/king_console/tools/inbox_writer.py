"""
收件箱写入工具 — 将规划方案提交到 agent_inbox/pending/。

街道委员会的智能体完成分析后，通过此工具将规划方案
写入收件箱，供大王在 Cursor 中审阅和决定是否执行。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # OneTakeMVP/
INBOX_DIR = BASE_DIR / "data" / "agent_inbox"
PENDING_DIR = INBOX_DIR / "pending"


def submit_to_inbox(
    title: str,
    body: str,
    priority: str = "normal",
    agent_id: str = "",
) -> Dict[str, Any]:
    """将规划方案提交到收件箱。

    Args:
        title: 方案标题（简明扼要）
        body: 方案正文（Markdown 格式，包含分析结果和建议操作）
        priority: 优先级 "normal" 或 "important"
        agent_id: 建议由哪个智能体执行（可选）

    Returns:
        {"ok": True, "message": ..., "filename": ...} 或
        {"ok": False, "error": ...}
    """
    if not title or not title.strip():
        return {"ok": False, "error": "标题不能为空"}

    if not body or not body.strip():
        return {"ok": False, "error": "方案正文不能为空"}

    title = title.strip()
    body = body.strip()

    if priority not in ("normal", "important"):
        priority = "normal"

    # 限制正文长度（防 token 爆炸写入过大文件）
    MAX_BODY_LENGTH = 8000
    if len(body) > MAX_BODY_LENGTH:
        body = body[:MAX_BODY_LENGTH] + f"\n\n... [方案已截断，原始长度: {len(body)} 字符]"

    PENDING_DIR.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    msg_id = str(uuid.uuid4())[:8]

    msg = {
        "id": msg_id,
        "source": "console_agent_plan",
        "priority": priority,
        "title": title,
        "body": body,
        "action_required": (
            f"请审阅此规划方案。"
            + (f"建议路由到 {agent_id} 执行。" if agent_id else "")
            + " 在 Cursor 中对硅炁说「读收件箱」查看。"
        ),
        "suggested_agent": agent_id or None,
        "created_at": now.isoformat().replace("+00:00", "Z"),
        "expires_at": (now + timedelta(hours=72)).isoformat().replace("+00:00", "Z"),
        "dedup_key": f"plan_{msg_id}",
    }

    fname = f"{now.strftime('%Y%m%d_%H%M%S')}_plan_{msg_id}.json"

    try:
        file_path = PENDING_DIR / fname
        file_path.parent.mkdir(parents=True, exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(msg, f, ensure_ascii=False, indent=2)

        return {
            "ok": True,
            "message": f"规划方案已提交到收件箱: {title}",
            "filename": fname,
            "id": msg_id,
            "hint": "大王在 Cursor 中说「读收件箱」即可查看此方案。",
        }
    except Exception as e:
        return {"ok": False, "error": f"写入收件箱失败: {e}"}
