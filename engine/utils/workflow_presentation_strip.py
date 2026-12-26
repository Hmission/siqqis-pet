"""
画布呈现字段剥离 — 持久化前从 nodes/edges 移除执行无关的样式（WORKFLOW_ENGINEERING_FILE_MASTER_SPEC §5）。

仅处理顶层 React Flow 字段。node.data 内可由 SSOT 再算的展示字段见
``utils/workflow_node_data_thin_save.strip_ssot_derivable_from_workflow_dict_inplace``（保存前调用）。
"""

from __future__ import annotations

import copy
from typing import Any, Dict, MutableMapping, Optional, Sequence


def strip_canvas_presentation_inplace(
    nodes: Optional[Sequence[Any]],
    edges: Optional[Sequence[Any]],
) -> None:
    """就地删除每条 node/edge 的 ``style`` 键（若存在）。"""
    for n in nodes or []:
        if isinstance(n, dict):
            n.pop("style", None)
    for e in edges or []:
        if isinstance(e, dict):
            e.pop("style", None)


def strip_canvas_presentation_from_workflow_dict_inplace(data: MutableMapping[str, Any]) -> None:
    """对主工作流或子工作流 dict 的 ``nodes``/``edges`` 列表执行呈现剥离。"""
    nodes = data.get("nodes")
    edges = data.get("edges")
    strip_canvas_presentation_inplace(
        nodes if isinstance(nodes, list) else None,
        edges if isinstance(edges, list) else None,
    )


def copy_workflow_dict_without_presentation(data: Dict[str, Any]) -> Dict[str, Any]:
    """深拷贝后剥离呈现字段，供版本快照 GET/compare 等路径（避免就地修改存储层返回的 dict）。"""
    out = copy.deepcopy(data)
    strip_canvas_presentation_from_workflow_dict_inplace(out)
    return out
