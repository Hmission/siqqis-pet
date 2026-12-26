"""大王锚定记忆写入工具（D7 King Anchors）。

从 memory_bus_impl._body 独立抽取，避免 return 闭环加载整个 2286 行模块。
轻量模块（≤100 行），供 agent_router_return_result_support 和 memory_bus 共用。

格式收敛 (Wave D D1-R4):
  - 唯一写入格式: king_anchors.json (结构化数组)
  - jsonl 双写已移除
  - 旧 jsonl 文件保留只读兼容
"""

from __future__ import annotations

import json
import sys as _sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

_BASE_DIR = Path(__file__).resolve().parent.parent.parent

# 解析 DATA_DIR — Wave D v1.1: 大王锚定记忆使用本地存储，免疫 NAS 抖动
# get_local_data_root() 永远返回 PROJECT_ROOT/data，不依赖 SIQQIS_DATA_PATH 环境变量
try:
    if str(_BASE_DIR) not in _sys.path:
        _sys.path.insert(0, str(_BASE_DIR))
    from utils.env_bootstrap import bootstrap as _bootstrap
    _bootstrap(verbose=False)
    from utils.storage_roots import get_local_data_root as _gdr
    DATA_DIR = _gdr()
except Exception:
    DATA_DIR = _BASE_DIR / "data"


def write_king_anchor(
    anchor: str,
    context: str = "general",
    precedence: int = 5,
    source: str = "manual",
    agent_id: str = "",
    session_id: str = "",
) -> Dict[str, Any]:
    """写入大王锚定记忆（ADR-0232 Wave B1 + Wave D 格式收敛）。

    仅写入 king_anchors.json（新 schema），不再同步追加 jsonl。
    """
    json_path = DATA_DIR / "agent_memory" / "king_anchors.json"
    json_path.parent.mkdir(parents=True, exist_ok=True)

    entry: Dict[str, Any] = {
        "anchor": str(anchor)[:200],
        "context": context,
        "precedence": precedence,
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": source,
        "agent_id": agent_id,
        "session_id": session_id,
    }

    # 读取现有，追加，去重
    existing: list[dict] = []
    if json_path.exists():
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                existing = data
            elif isinstance(data, dict) and "anchors" in data:
                existing = data.get("anchors", [])
        except Exception:
            pass

    # 去重
    new_key = (entry["anchor"] + entry["context"])[:100]
    existing = [
        e for e in existing
        if (e.get("anchor", "") + e.get("context", ""))[:100] != new_key
    ]
    existing.append(entry)

    # 最多保留 50 条
    if len(existing) > 50:
        existing = existing[-50:]

    json_path.write_text(
        json.dumps(existing, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return entry
