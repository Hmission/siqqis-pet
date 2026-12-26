# D-FORMAT:v1
"""部署形态声明表统一读取器 — SSOT: `config/deployed_services.json`。

定位:
  - 任何"这个器官/服务在不在本机此仓形态里"的判断一律走本模块，禁止在调用方
    各写一份 if 补丁（R2 纪律：新巡检/新评分必读部署形态表）。
  - 已有两处历史副本（`daemon/health.py::_service_deployed`、
    `scripts/agent/kernel_judge.py::_service_deployed`）保持不动，收编列 ADR 遗留。

口径:
  - 表/条目缺失 → 保守按"在形"（宁吵勿默），与 R2 一致。
  - 60s 进程内 mtime 缓存：daemon/长驻 API 免每轮磁盘读。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List

_ROOT = Path(__file__).resolve().parent.parent
TABLE_PATH = _ROOT / "config" / "deployed_services.json"

_CACHE: Dict[str, Any] = {"loaded_at": 0.0, "table": {}}
_CACHE_TTL_SECONDS = 60.0


def _table() -> Dict[str, Any]:
    now = time.time()
    if _CACHE["table"] and now - _CACHE["loaded_at"] < _CACHE_TTL_SECONDS:
        return _CACHE["table"]
    try:
        data = json.loads(TABLE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    _CACHE["table"] = data
    _CACHE["loaded_at"] = now
    return data


def reset_cache() -> None:
    """测试/热更新用：强制下次读取重新落盘解析。"""
    _CACHE["table"] = {}
    _CACHE["loaded_at"] = 0.0


def service_deployed(name: str, default: bool = True) -> bool:
    """服务是否在形（deployed=true）。条目缺失返回 default（保守 True=宁吵勿默）。"""
    entry = (_table().get("services") or {}).get(name)
    if not isinstance(entry, dict):
        return default
    return bool(entry.get("deployed", default))


def listening_port_targets() -> List[Dict[str, Any]]:
    """在形且探针类型为 port_listen 的服务清单（网络形态健康分的唯一分母来源）。"""
    out: List[Dict[str, Any]] = []
    for name, entry in (_table().get("services") or {}).items():
        if not isinstance(entry, dict) or not bool(entry.get("deployed", True)):
            continue
        probe = entry.get("probe") or {}
        if not isinstance(probe, dict) or probe.get("type") != "port_listen":
            continue
        port = probe.get("port")
        if isinstance(port, int):
            out.append({"name": name, "host": str(probe.get("host") or "127.0.0.1"), "port": port})
    return out


def capability_node_scope(node_id: str) -> str:
    """九链/天体仪能力节点的部署形态：'mother'（在形，默认）| 'product'（不在母仓此体）。"""
    entry = (_table().get("capability_nodes") or {}).get(str(node_id))
    if not isinstance(entry, dict):
        return "mother"
    scope = str(entry.get("scope") or "mother").strip().lower()
    return scope if scope in ("mother", "product") else "mother"


def capability_node_evidence(node_id: str) -> str:
    entry = (_table().get("capability_nodes") or {}).get(str(node_id))
    if isinstance(entry, dict):
        return str(entry.get("evidence") or "")
    return ""


def out_of_scope_capability_nodes() -> Dict[str, str]:
    """所有声明为 product（母仓不在形）的能力节点 → {node_id: evidence}。"""
    nodes = _table().get("capability_nodes") or {}
    return {
        str(nid): capability_node_evidence(nid)
        for nid in nodes
        if capability_node_scope(str(nid)) != "mother"
    }


def capability_node_probe_paths(node_id: str) -> List[str]:
    """器官的结构化探针路径/前缀（可选字段 probe_paths）。

    #GT GT03 | ADR-0384 E2：形态门执法点需要「路径 → 器官」反查，而 evidence 是
    自由文本，不足以做精确判定。probe_paths 为**可选**字段，缺失时由
    find_capability_node_by_path 回退到从 evidence 抽路径样 token（向后兼容，
    不要求存量 10 个 product 节点立即补字段）。
    """
    entry = (_table().get("capability_nodes") or {}).get(str(node_id))
    if isinstance(entry, dict):
        raw = entry.get("probe_paths")
        if isinstance(raw, list):
            return [str(x).strip() for x in raw if str(x).strip()]
    return []


_PROBE_TOKEN_MIN_LEN = 12


def _norm_rel_path(raw) -> str:
    """归一仓内相对路径。

    GT01/GT06 细节纪律：**不得用 `lstrip('./')`** —— lstrip 按字符集剥离，
    会把 `.qoder/hooks/x.py` 误剥成 `qoder/hooks/x.py`（点开头目录全仓大量存在：
    .qoder/.cursor/.githooks/.github）。只剥显式 `./` 前缀。
    """
    s = str(raw or "").strip().replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def find_capability_node_by_path(rel_path: str) -> tuple:
    """路径 → 形态门器官反查。返回 (node_id | None, match_kind)。

    match_kind:
      'probe_paths' — 结构化探针精确命中（首选判据）
      'evidence'    — 从 evidence 文本抽路径样 token 命中（回退判据，较弱）
      ''            — 未命中（不代表属于母仓，只代表形态门未登记该路径）

    GT03：未命中且路径在母仓不存在时，调用方应判为 `unregistered`
    （先登记再下结论），**不得**直接当成「实体缺失/从未落地」。
    匹配只允许「输入路径 == 探针」或「输入路径以探针为前缀」，
    不反向包含，避免短路径（如 'tests'）误命中具体探针。
    """
    import re as _re

    p = _norm_rel_path(rel_path)
    if not p:
        return None, ""
    nodes = _table().get("capability_nodes") or {}

    for nid in nodes:
        for probe in capability_node_probe_paths(nid):
            pn = _norm_rel_path(probe)
            if pn and (p == pn or p.startswith(pn)):
                return str(nid), "probe_paths"

    token_re = _re.compile(
        r"[A-Za-z0-9_][A-Za-z0-9_.\-/]*\.(?:py|json|html|js|ts|tsx|md|sql|yml|yaml)"
        r"|[A-Za-z0-9_\-]+(?:/[A-Za-z0-9_.\-]+)+/"
    )
    for nid in nodes:
        for tok in token_re.findall(capability_node_evidence(nid)):
            tn = _norm_rel_path(tok)
            if len(tn) >= _PROBE_TOKEN_MIN_LEN and (p == tn or p.startswith(tn)):
                return str(nid), "evidence"
    return None, ""
