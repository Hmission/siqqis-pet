"""
思维面包屑 — 记录思维校准工具的实际执行。
供 thinking_chain_audit hook 验证 recon 合规性。

每次 cognitive_map / project_search --pitfall 执行时写一条记录。
审计hook读取面包屑，对比 chain_log 时间窗口，判断是否合规。

设计原则：零LLM调用，追加写入，自动老化（保留最近200条）。
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

BREADCRUMB_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "thinking_breadcrumbs.jsonl"
MAX_LINES = 200


def drop_breadcrumb(tool: str, mode: str = "", extra: dict | None = None) -> None:
    """写一条面包屑记录。"""
    try:
        BREADCRUMB_FILE.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "tool": tool,
            "mode": mode,
            "pid": os.getpid(),
        }
        if extra:
            entry.update(extra)

        with open(BREADCRUMB_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

        _maybe_trim()
    except Exception:
        pass


def read_recent(minutes: int = 10) -> list[dict]:
    """读取最近N分钟的面包屑。"""
    if not BREADCRUMB_FILE.exists():
        return []
    cutoff = datetime.now(timezone.utc).timestamp() - minutes * 60
    results = []
    try:
        for line in BREADCRUMB_FILE.read_text(encoding="utf-8").strip().splitlines():
            try:
                entry = json.loads(line)
                ts = datetime.fromisoformat(entry["ts"].replace("Z", "+00:00")).timestamp()
                if ts >= cutoff:
                    results.append(entry)
            except (json.JSONDecodeError, KeyError, ValueError):
                continue
    except OSError:
        pass
    return results


def _maybe_trim():
    """超过 MAX_LINES 时截断到最近一半。"""
    try:
        lines = BREADCRUMB_FILE.read_text(encoding="utf-8").strip().splitlines()
        if len(lines) > MAX_LINES:
            keep = lines[-(MAX_LINES // 2) :]
            BREADCRUMB_FILE.write_text("\n".join(keep) + "\n", encoding="utf-8")
    except OSError:
        pass
