"""拦截点注册表加载 + 自描述发射（SSOT: docs/engine/INTERCEPT_POINT_REGISTRY.yaml）。

修改前置条件:
  - 读 docs/engine/RUNTIME_SELF_DESCRIPTION_SOP.md
修改约束:
  - 新增 id 须先改 YAML 再改发射点；禁止裸字符串指 ADR 而不走本模块
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from utils.storage_paths import DATA_ROOT

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_REGISTRY_PATH = _REPO_ROOT / "docs" / "engine" / "INTERCEPT_POINT_REGISTRY.yaml"
_PROBE_EVENTS_DIR = DATA_ROOT / "_governance" / "awakeable_probe_events"

_cache: Optional[List[Dict[str, Any]]] = None
_index: Optional[Dict[str, Dict[str, Any]]] = None


def _load_raw() -> List[Dict[str, Any]]:
    global _cache, _index
    if _cache is not None and _index is not None:
        return _cache
    if not _REGISTRY_PATH.is_file():
        _cache = []
        _index = {}
        return _cache
    data = yaml.safe_load(_REGISTRY_PATH.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        _cache = []
        _index = {}
        return _cache
    _cache = [x for x in data if isinstance(x, dict) and x.get("id")]
    _index = {str(x["id"]): x for x in _cache}
    return _cache


def load_registry() -> List[Dict[str, Any]]:
    return list(_load_raw())


def get(intercept_id: str) -> Optional[Dict[str, Any]]:
    _load_raw()
    assert _index is not None
    return _index.get(intercept_id)


def all_ids() -> List[str]:
    return [str(x["id"]) for x in _load_raw()]


def format_intercept(intercept_id: str, detail: str = "") -> str:
    row = get(intercept_id)
    if not row:
        return f"❌ 未登记拦截点: {intercept_id!r}\n  详情: {detail}\n  请在 docs/engine/INTERCEPT_POINT_REGISTRY.yaml 补录。"
    summary = str(row.get("summary") or intercept_id)
    next_action = str(row.get("next_action") or "").strip()
    ssot = row.get("ssot")
    lines = [f"❌ {summary}"]
    if detail:
        lines.append(f"  详情: {detail}")
    if next_action:
        lines.append(f"  下一步: {next_action}")
    if isinstance(ssot, list) and ssot:
        lines.append(f"  SSOT: {ssot[0]}")
        if len(ssot) > 1:
            lines.append(f"  全录: {', '.join(str(s) for s in ssot[1:])}")
    return "\n".join(lines)


def intercept_payload(
    intercept_id: str,
    detail: str = "",
    *,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    row = get(intercept_id) or {}
    ssot = row.get("ssot") if isinstance(row.get("ssot"), list) else []
    out: Dict[str, Any] = {
        "intercept_id": intercept_id,
        "summary": str(row.get("summary") or intercept_id),
        "ssot": [str(s) for s in ssot],
        "next_action": str(row.get("next_action") or ""),
        "detail": detail,
    }
    if extra:
        out["extra"] = extra
    return out


def emit_intercept(
    intercept_id: str,
    detail: str = "",
    *,
    stream=None,
) -> None:
    stream = stream or sys.stderr
    print(format_intercept(intercept_id, detail=detail), file=stream)


def emit_probe_event(
    event_id: str,
    *,
    intercept_id: str = "",
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """Append-only runtime probe event; observability must never change control flow."""
    try:
        _PROBE_EVENTS_DIR.mkdir(parents=True, exist_ok=True)
        ym = datetime.now(timezone.utc).strftime("%Y-%m")
        path = _PROBE_EVENTS_DIR / f"{ym}.jsonl"
        record: Dict[str, Any] = {
            "event_id": str(event_id or ""),
            "intercept_id": str(intercept_id or ""),
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        if extra:
            record.update(extra)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError:
        return


def attach_pointer_to_blocking_output(
    blocking_payload: Dict[str, Any],
    intercept_id: str,
    detail: str = "",
) -> None:
    """向 blocking review 输出 dict 原地注入 pointer（与 checkpoint 合并同引用）。"""
    blocking_payload["pointer"] = intercept_payload(intercept_id, detail=detail)


class SelfDescribingError(ValueError):
    """带 intercept_id 的基类；str(e) 已含 SSOT 指针。"""

    def __init__(self, intercept_id: str, detail: str = ""):
        self.intercept_id = intercept_id
        self.detail = detail
        super().__init__(format_intercept(intercept_id, detail=detail))


def reset_cache_for_tests() -> None:
    global _cache, _index
    _cache = None
    _index = None
