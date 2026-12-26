"""端口命名注册表 — 管道免疫系统唯一真相源

修改前置条件:
  - 已读 `docs/workflow_studio/NODE_REGISTRATION_AND_PINS_SPEC.md`（通道/handle/SSOT）
  - 变更常量前 Grep 读者：`workflow_wiring_validator`、`workflow_flatten_*`、`port_mapping`、`human_review/web_ui` 引脚常量
修改约束:
  - `STANDARD_*` / `DTYPE_TO_CHANNEL` / QC 边助手变更须同批更新契约单测（如 `tests/test_port_mapping_refactor.py`）
  - 禁止仅改本文件而不同步画布注册与 `agents` 引脚模型
代码级711锚点: docs/platform/CODE_LEVEL_711_MINIMUM_SSOT.md
711·自验证: tests/test_port_mapping_refactor.py；workflow_studio 契约测按需同批
"""
import re
from typing import Dict, List, Optional, Set, Tuple

# 4 标准模态通道（text/json/task_batch 统一收敛到 data 主链）
STANDARD_4CH: Tuple[str, ...] = ('data', 'image', 'audio', 'video')
STANDARD_CHANNELS: Tuple[str, ...] = STANDARD_4CH

# [向下兼容] 旧 5 通道位置式定义，仅供历史 handle 推断使用。
LEGACY_STANDARD_CHANNELS: Tuple[str, ...] = ('text', 'json', 'image', 'audio', 'video')

# dataType 字符串 → 输入 handle 名（SSOT，消除各模块硬编码）
DTYPE_TO_CHANNEL: Dict[str, str] = {
    'data': 'dataIn',
    'text': 'textIn',
    'json': 'jsonIn',
    'image': 'imageIn',
    'audio': 'audioIn',
    'video': 'videoIn',
    'task_batch': 'taskBatchIn',
}

# L2 handle → L3 语义名映射
L2_TO_L3: Dict[str, str] = {
    'dataOut': 'data',   # 4 通道
    'textOut': 'text',
    'jsonOut': 'json',
    'imageOut': 'image',
    'audioOut': 'audio',
    'videoOut': 'video',
}

# L3 → L2 反向映射
L3_TO_L2: Dict[str, str] = {v: k for k, v in L2_TO_L3.items()}

# 输入/输出端口名集合（含 4 通道新 handle）
CHANNEL_IN_NAMES: Set[str] = {'dataIn', 'textIn', 'jsonIn', 'imageIn', 'audioIn', 'videoIn'}
CHANNEL_OUT_NAMES: Set[str] = {'dataOut', 'textOut', 'jsonOut', 'imageOut', 'audioOut', 'videoOut'}

# 标准主链端口定义（用于 canvas_node_factory 等）
STANDARD_6CH: List[Tuple[str, str, str, str]] = [
    ("dataIn",      "dataOut",      "数据",     "data"),
    ("imageIn",     "imageOut",     "图像",     "image"),
    ("audioIn",     "audioOut",     "音频",     "audio"),
    ("videoIn",     "videoOut",     "视频",     "video"),
]

# 类型列表（用于 wiring_validator、migrate 脚本）
STANDARD_6CH_TYPES: List[str] = list(STANDARD_CHANNELS)

# 顺序元组（用于 workflow_flatten_io）
STANDARD_6CH_ORDER: Tuple[str, ...] = STANDARD_CHANNELS

# 输入输出端口名列表
STANDARD_6CH_PORT_NAMES_IN: List[str] = [ch[0] for ch in STANDARD_6CH]
STANDARD_6CH_PORT_NAMES_OUT: List[str] = [ch[1] for ch in STANDARD_6CH]

# 标签
STANDARD_6CH_LABELS: List[str] = [ch[2] for ch in STANDARD_6CH]

# 颜色映射
STANDARD_6CH_COLORS: Dict[str, str] = {
    'data': '#ff4d4f',
    'image': '#fa8c16',
    'audio': '#13c2c2',
    'video': '#722ed1',
}


def validate_port_name(name: str) -> bool:
    """校验端口名是否在白名单内"""
    return name in CHANNEL_IN_NAMES or name in CHANNEL_OUT_NAMES or name in STANDARD_CHANNELS


def resolve_handle(handle_name: str) -> str:
    """L2 handle → L3 语义名。未知 handle 原样返回。"""
    return L2_TO_L3.get(handle_name, handle_name)


# 输入端口 handle → L3 模态
HANDLE_TO_MODALITY: Dict[str, str] = {
    **L2_TO_L3,
    **{ch[0]: ch[3] for ch in STANDARD_6CH},
}


def get_modality_from_handle(handle_name: str) -> Optional[str]:
    """从端口 handle 推断 L3 模态。支持 textOut/textIn、data-in-N/data-out-N。未知返回 None。"""
    if not handle_name:
        return None
    # 精确匹配
    if handle_name in HANDLE_TO_MODALITY:
        return HANDLE_TO_MODALITY[handle_name]
    # data-in-N / data-out-N
    m = re.match(r".*data-(?:in|out)-(\d+).*", handle_name)
    if m:
        idx = int(m.group(1))
        # 历史 5 通道位置式：0=text, 1=json, 2=image, 3=audio, 4=video。
        # 回退四模态主链后，text/json/task_batch 一律折叠到 data。
        legacy_index_map = {
            0: 'data',
            1: 'data',
            2: 'image',
            3: 'audio',
            4: 'video',
        }
        if idx in legacy_index_map:
            return legacy_index_map[idx]
        if 0 <= idx < len(STANDARD_6CH_TYPES):
            return STANDARD_6CH_TYPES[idx]
    # 后缀匹配（如 node-1-textOut）
    for h, mod in HANDLE_TO_MODALITY.items():
        if handle_name.endswith("-" + h) or handle_name == h:
            return mod
    return None


# CP-PREG-001: 边分类 — 区分执行边(控制流)与数据边(负载流)
# 六维: TR=edge_classify|CL=execution|LY=L2模式层|CP=CP-PREG-001|ST=classifying|SG=edge_gate
# 判定规则: connectionType=execution OR handle含execution/exec-out/exec-in
# 执行边被 parse_edges_to_port_mappings 跳过，不创建端口映射 → 数据流不依赖执行边
def is_execution_edge(edge) -> bool:
    """Unified check: is this edge an execution (control flow) edge?"""
    edge_data = edge.get("data", {}) if isinstance(edge, dict) else (getattr(edge, "data", None) or {})
    if isinstance(edge_data, dict):
        conn_type = edge_data.get("connectionType", "")
    else:
        conn_type = ""
    if conn_type == "execution":
        return True
    if not conn_type:
        source_handle = edge.get("sourceHandle", "") if isinstance(edge, dict) else (getattr(edge, "sourceHandle", None) or "")
        target_handle = edge.get("targetHandle", "") if isinstance(edge, dict) else (getattr(edge, "targetHandle", None) or "")
        sh = (source_handle or "").lower()
        th = (target_handle or "").lower()
        # 任一端含 execution-in/out（常见 node-7-execution-in）
        if "execution" in sh or "execution" in th:
            return True
        # 画布执行柄常写作 exec-out-N / exec-in（无 execution 子串）；快照缺 connectionType 时仍须判为执行边
        for frag in ("exec-out", "exec-in"):
            if frag in sh or frag in th:
                return True
        # 无 connectionType 的边默认视为执行边（数据边必有显式 connectionType: "data"）
        # 修复: test-execution API 传入的 generic output→input 边也正确识别为执行边
        return True
    return False


def is_data_edge(edge) -> bool:
    """Unified check: is this edge a data (payload flow) edge?

    ADR-0260: Used by compute_execution_order to treat data dependencies
    as directional constraints in topological sort.
    """
    edge_data = edge.get("data", {}) if isinstance(edge, dict) else (getattr(edge, "data", None) or {})
    if isinstance(edge_data, dict):
        conn_type = edge_data.get("connectionType", "")
    else:
        conn_type = ""
    return conn_type == "data"


def is_qc_retry_edge(edge) -> bool:
    """Unified check: is this edge a qc-retry(control rollback) edge?"""
    edge_data = edge.get("data", {}) if isinstance(edge, dict) else (getattr(edge, "data", None) or {})
    conn_type = edge_data.get("connectionType", "") if isinstance(edge_data, dict) else ""
    if conn_type == "qc-retry":
        return True
    source_handle = edge.get("sourceHandle", "") if isinstance(edge, dict) else (getattr(edge, "sourceHandle", None) or "")
    target_handle = edge.get("targetHandle", "") if isinstance(edge, dict) else (getattr(edge, "targetHandle", None) or "")
    sh = (source_handle or "").lower()
    th = (target_handle or "").lower()
    if "qc-retry" in sh or "qc-retry" in th:
        return True
    # 历史画布：qcRetryOut / qcRetryIn（无连字符）
    shn = sh.replace("-", "").replace("_", "")
    thn = th.replace("-", "").replace("_", "")
    return "qcretry" in shn or "qcretry" in thn


def is_retry_only_data_edge(edge) -> bool:
    """
    判断是否为仅在 qc_retry/打回路径下参与的“替代数据边”。

    典型例子：
    - human_qc.revisionOut -> data_select.revisionIn

    这类边不能参与首轮主链拓扑排序，否则会把重试路径依赖错误地并入主链。
    """
    edge_data = edge.get("data", {}) if isinstance(edge, dict) else (getattr(edge, "data", None) or {})
    source_handle = edge.get("sourceHandle", "") if isinstance(edge, dict) else (getattr(edge, "sourceHandle", None) or "")
    target_handle = edge.get("targetHandle", "") if isinstance(edge, dict) else (getattr(edge, "targetHandle", None) or "")
    source_handle = (source_handle or "").lower()
    target_handle = (target_handle or "").lower()

    ports: Set[str] = set()
    top_level_port_mappings = edge.get("portMappings", []) if isinstance(edge, dict) else (getattr(edge, "portMappings", None) or [])
    if isinstance(edge_data, dict):
        for mapping in (edge_data.get("portMappings", []) or []) + list(top_level_port_mappings):
            if not isinstance(mapping, dict):
                continue
            src = str(mapping.get("source_port") or "").strip().lower()
            tgt = str(mapping.get("target_port") or "").strip().lower()
            if src:
                ports.add(src)
            if tgt:
                ports.add(tgt)

    ports.update({source_handle, target_handle})
    ports.discard("")

    return any("revisionout" in value or "revisionin" in value for value in ports)
