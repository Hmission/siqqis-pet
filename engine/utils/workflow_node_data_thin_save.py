"""
保存侧「薄写」：从 node.data 剥离加载链可从 SSOT 再算出的展示缓存。

与 utils/node_enrichment.py 加载物化对称：
- api_*：配置中心 + service_type 模板可还原 name/label/description/icon/color/api_config_name
- IO/LOGIC 原子：AgentRegistry 可还原名称、描述、图标、引脚展示

不删除：config（含 api_config_id）、customLabel、position、引脚 id/拓扑、用户参数、runtime 等。

收束风险：设置环境变量 ``WORKFLOW_THIN_SAVE_SSOT=0`` 可关闭薄写（导出/直读 JSON 场景）。
"""

from __future__ import annotations

import os
from typing import Any, Sequence

_SSOT_DERIVABLE_API_KEYS = ("description", "icon", "color")
_SSOT_DERIVABLE_API_KEYS_NO_CUSTOM = ("name", "label", "api_config_name")
_SSOT_DERIVABLE_IO_LOGIC_KEYS = ("name", "label", "description", "icon", "color")


def _thin_save_enabled() -> bool:
    v = os.environ.get("WORKFLOW_THIN_SAVE_SSOT", "1").strip().lower()
    return v not in ("0", "false", "no", "off")


def strip_ssot_derivable_node_data_inplace(nodes: Sequence[Any] | None) -> None:
    """
    持久化前就地删除 node.data 内可由注册表/网关模板重建的展示字段。

    无 customLabel 的 api 节点同时删除 name/label/api_config_name（保留 config.api_config_id）。
    """
    if not _thin_save_enabled():
        return
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        data = node.get("data")
        if not isinstance(data, dict):
            continue
        ntid = str(data.get("nodeTypeId") or "").strip()
        cat = str(data.get("nodeCategory") or "").strip().lower()

        if ntid.startswith("api_"):
            for k in _SSOT_DERIVABLE_API_KEYS:
                data.pop(k, None)
            if not str(data.get("customLabel") or "").strip():
                for k in _SSOT_DERIVABLE_API_KEYS_NO_CUSTOM:
                    data.pop(k, None)
        elif cat in ("io", "logic"):
            for k in _SSOT_DERIVABLE_IO_LOGIC_KEYS:
                data.pop(k, None)


def strip_ssot_derivable_from_workflow_dict_inplace(payload: Any) -> None:
    """对含 nodes 列表的工作流/子工作流 dict 执行薄写。"""
    if not _thin_save_enabled():
        return
    if not isinstance(payload, dict):
        return
    nodes = payload.get("nodes")
    if isinstance(nodes, list):
        strip_ssot_derivable_node_data_inplace(nodes)
