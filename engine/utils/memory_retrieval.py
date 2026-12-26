"""Memory Retrieval — 结构化长记忆按需检索

用途：从 data/agent_memory/pitfalls.json 按领域标签 / 专工名 / 类型检索坑记录，
     替代全量加载 200+ 行 Markdown 的旧方式。
"""

import json
from pathlib import Path
from typing import List, Dict, Optional

from database.storage_bridge import storage


def _load_repo_pitfalls() -> List[Dict]:
    """回退读取仓库内置 pitfall 种子，避免后端切换后搜索失忆。"""
    pitfall_path = Path(__file__).resolve().parent.parent / "data" / "agent_memory" / "pitfalls.json"
    if not pitfall_path.exists():
        return []
    data = json.loads(pitfall_path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else data.get("pitfalls", [])


def load_pitfalls() -> List[Dict]:
    """加载全部坑记录。"""
    stored = storage.load_pitfalls()
    seeded = _load_repo_pitfalls()
    if not seeded:
        return stored
    merged = {item.get("id"): item for item in seeded if isinstance(item, dict)}
    for item in stored:
        if isinstance(item, dict):
            merged[item.get("id")] = item
    return list(merged.values())


def query_pitfalls(
    domain: Optional[str] = None,
    specialist: Optional[str] = None,
    pitfall_type: Optional[str] = None,
) -> List[Dict]:
    """按条件检索坑记录。

    Args:
        domain: 领域标签（如 "canvas", "backend", "pipeline"）
        specialist: 专工 ID（如 "liu-yi-fei", "hei-xiong-jing"）
        pitfall_type: 坑类型（如 "重复逻辑", "数据链断裂", "作风问题"）

    Returns:
        匹配的坑记录列表
    """
    pitfalls = load_pitfalls()
    results = []
    for p in pitfalls:
        if domain and domain not in p.get("domain", []):
            continue
        if specialist and specialist not in p.get("specialists", []):
            continue
        if pitfall_type and p.get("pitfall_type", p.get("type")) != pitfall_type:
            continue
        results.append(p)
    return results


def format_pitfalls_summary(pitfalls: List[Dict]) -> str:
    """将坑记录格式化为简洁摘要（给 AI 读的，省 Token）。"""
    if not pitfalls:
        return "无相关坑记录。"
    lines = []
    for p in pitfalls:
        lines.append(f"坑{p['id']}：{p['title']}（{p.get('pitfall_type', p.get('type', 'unknown'))}）→ {p['prevention']}")
    return "\n".join(lines)
