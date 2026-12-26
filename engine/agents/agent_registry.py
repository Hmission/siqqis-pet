"""
Agent Node Registry - 智能体节点注册中心

提供中心化的注册机制，让后端已实现的智能体能被画布前端识别和调用。

修改前置条件:
- 先确认前端画布只消费 data/image/audio/video 四通道，业务语义走 semanticName
- 改 PortDefinition 时同步检查 services/context_port_mapping.py 的语义映射
修改约束:
- 不允许把业务语义重新编码回前端 port id
- 兼容字段只用于过渡，新增注册必须优先写标准通道名
- 新增 `node_type_id` 须满足 `feature-fullstack-checklist`（注册 / handler 或 executor / 右键菜单 / 契约测），禁止只改本文件
- 禁止以注册表补丁倒逼 `pipeline/` 或扁平执行链改语义；缺口在注册与全栈补全侧解决
"""

from typing import Dict, Any, List, Optional, Callable, Type, Union
from dataclasses import dataclass, field
from enum import Enum
import logging

logger = logging.getLogger(__name__)


class PortType(Enum):
    """端口数据类型 — 只按模态区分，不按业务语义区分
    
    设计原则（PIN_TYPE_SIMPLIFICATION_AND_CONTAINER_ARCHITECTURE_PLANNING + P0-4 类型合并）：
    - DATA 统一所有文本/结构化数据（原 TEXT + JSON 合并）
    - LLM 输出不可控，类型校验在节点内部而非连线层面
    - 音频按子类型区分（配音/配乐/音效）防止填错
    - 壳子标准 4 通道：DATA / IMAGE / AUDIO / VIDEO
    - 已删除的业务语义类型：STORYBOARD/CHARACTER/QC_RESULT/ARRAY/TEXT/JSON
      → 旧数据通过 normalize_port_type() 自动映射
    """
    DATA = "data"               # 数据（文本+结构化，原 TEXT+JSON 合并）
    TEXT = "text"               # [向下兼容] 等价于 DATA，新代码请用 DATA
    JSON = "json"               # [向下兼容] 等价于 DATA，新代码请用 DATA
    IMAGE = "image"             # 图像
    VIDEO = "video"             # 视频
    AUDIO = "audio"             # 音频（通用）
    AUDIO_VOICEOVER = "audio_voiceover"  # 配音
    AUDIO_BGM = "audio_bgm"    # 背景音乐
    AUDIO_SFX = "audio_sfx"    # 音效
    TASK_BATCH = "task_batch"   # 任务批次（专用：任务派发→下游集群扇出执行）
    ANY = "any"                 # 任意类型


# ── 旧类型 → 新类型 兼容映射（加载旧数据时自动转换） ──
_LEGACY_PORT_TYPE_MAP = {
    "text": PortType.DATA,
    "json": PortType.DATA,
    "storyboard": PortType.DATA,
    "character": PortType.DATA,
    "qc_result": PortType.DATA,
    "array": PortType.DATA,
    "object": PortType.DATA,
    "number": PortType.DATA,
    "boolean": PortType.DATA,
    "integer": PortType.DATA,
    "float": PortType.DATA,
}


def normalize_port_type(raw: str) -> PortType:
    """将原始类型字符串转为 PortType，自动兼容旧类型名

    P0-4: text/json 统一映射到 DATA
    >>> normalize_port_type("text")        # → PortType.DATA
    >>> normalize_port_type("json")        # → PortType.DATA
    >>> normalize_port_type("storyboard")  # → PortType.DATA
    >>> normalize_port_type("unknown")     # → PortType.ANY
    """
    if isinstance(raw, PortType):
        if raw in (PortType.TEXT, PortType.JSON):
            return PortType.DATA
        return raw
    raw_lower = (raw or "").strip().lower()
    if raw_lower in _LEGACY_PORT_TYPE_MAP:
        return _LEGACY_PORT_TYPE_MAP[raw_lower]
    for pt in PortType:
        if pt.value == raw_lower:
            return pt
    return PortType.ANY


def normalize_canvas_port_type(raw: str) -> PortType:
    """前端画布暴露口径：只输出 data/image/audio/video 四通道。"""
    normalized = normalize_port_type(raw)
    if normalized in (
        PortType.DATA,
        PortType.TEXT,
        PortType.JSON,
        PortType.TASK_BATCH,
        PortType.ANY,
    ):
        return PortType.DATA
    if normalized in (
        PortType.AUDIO,
        PortType.AUDIO_VOICEOVER,
        PortType.AUDIO_BGM,
        PortType.AUDIO_SFX,
    ):
        return PortType.AUDIO
    return normalized


class AgentCategory(Enum):
    """智能体分类 — 按功能角色分类，不按业务领域
    
    设计原则：集群和智能体是纯容器，不需要领域特定的 category。
    已删除的领域分类：STORYBOARD/CHARACTER/SCENE_IMAGE/VIDEO_SEGMENT/
    COMPOSITING/SCENE_PLANNING/SHOT_GENERATION/SHOT_POSTPROCESS/ANIMATION
    → 旧值通过 normalize_agent_category() 自动映射到 GENERATION/QC
    """
    # 功能角色分类
    IO = "io"                        # 输入输出节点
    LOGIC = "logic"                  # 逻辑控制节点
    GENERATION = "generation"        # 生成类（文本/图像/视频/音频）
    QC = "qc"                        # 质检类
    UTILITY = "utility"              # 工具/通用
    API = "api"                      # API 调用类
    DATA = "data"                    # 数据处理
    SYSTEM = "system"                # 系统组件
    COMPOSITE_AGENT = "composite_agent"  # 复合智能体（保留，引擎用）


# ── 旧 AgentCategory 值 → 新值 兼容映射 ──
_LEGACY_CATEGORY_MAP = {
    "storyboard": AgentCategory.GENERATION,
    "character": AgentCategory.GENERATION,
    "scene_image": AgentCategory.GENERATION,
    "video_segment": AgentCategory.GENERATION,
    "audio": AgentCategory.GENERATION,
    "compositing": AgentCategory.GENERATION,
    "scene_planning": AgentCategory.GENERATION,
    "shot_generation": AgentCategory.GENERATION,
    "shot_postprocess": AgentCategory.GENERATION,
    "animation": AgentCategory.GENERATION,
}


def normalize_agent_category(raw: str) -> AgentCategory:
    """将原始分类字符串转为 AgentCategory，自动兼容旧分类名"""
    if isinstance(raw, AgentCategory):
        return raw
    raw_lower = (raw or "").strip().lower()
    if raw_lower in _LEGACY_CATEGORY_MAP:
        return _LEGACY_CATEGORY_MAP[raw_lower]
    for cat in AgentCategory:
        if cat.value == raw_lower:
            return cat
    return AgentCategory.UTILITY


@dataclass
class PortDefinition:
    """端口定义。description 为界面短标签，tooltip 为 hover 长说明（可选）。"""
    name: str
    port_type: PortType
    description: str = ""  # 界面显示的短标签
    required: bool = True
    tooltip: str = ""  # hover 弹出的详情说明，空则前端用 description 作为 tooltip
    semantic_name: str = ""  # 业务语义名；为空时回退到 name

    def to_dict(self, index: int = -1) -> Dict[str, Any]:
        d = {
            "name": self.name,
            "type": self.port_type.value,
            "description": self.description,
            "required": self.required,
        }
        if self.semantic_name and self.semantic_name != self.name:
            d["semanticName"] = self.semantic_name
        if index >= 0:
            d["index"] = index
        return d

    @property
    def semantic_name_or_name(self) -> str:
        return self.semantic_name or self.name

    def _build_canvas_port_id(self, normalized_type: PortType, direction: str, index: int) -> str:
        suffix = "In" if direction == "input" else "Out"
        base = f"{normalized_type.value}{suffix}"
        if index <= 0:
            return base
        return f"{base}{index}"

    def to_unified_dict(self, direction: str, index: int = -1) -> Dict[str, Any]:
        normalized_type = normalize_canvas_port_type(self.port_type)
        port_id = self._build_canvas_port_id(normalized_type, direction, max(index, 0))
        semantic_name = self.semantic_name_or_name
        d = {
            "id": port_id,
            "type": "data",
            "direction": direction,
            "dataType": normalized_type.value,
            "semanticName": semantic_name,
            "label": self.description or semantic_name,
            "description": self.tooltip if self.tooltip else (self.description or semantic_name),
            "required": self.required,
        }
        if index >= 0:
            d["index"] = index
        return d


@dataclass
class ConfigField:
    """配置字段定义"""
    name: str
    field_type: str  # string, number, boolean, select, textarea
    label: str
    default: Any = None
    description: str = ""
    required: bool = False
    options: List[Dict[str, str]] = field(default_factory=list)  # 用于 select 类型
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    
    def to_dict(self) -> Dict[str, Any]:
        result = {
            "name": self.name,
            "type": self.field_type,
            "label": self.label,
            "default": self.default,
            "description": self.description,
            "required": self.required,
        }
        if self.options:
            result["options"] = self.options
        if self.min_value is not None:
            result["min"] = self.min_value
        if self.max_value is not None:
            result["max"] = self.max_value
        return result


class NodeLevel(Enum):
    """节点可用层级"""
    MAIN_CANVAS = "main"           # 主画布（业务流水线）
    CLUSTER_CANVAS = "cluster"     # 集群内部画布
    AGENT_CANVAS = "agent"         # 智能体内部画布
    ALL = "all"                    # 所有层级


class NodeType(Enum):
    """节点类型（资产库分类）"""
    CLUSTER = "cluster"              # 智能体集群（预封装流程）
    COMPOSITE_AGENT = "composite_agent"  # 复合智能体（可编辑内部）
    BASIC_AGENT = "basic_agent"      # 基础智能体（不可编辑内部）
    ATOMIC = "atomic"                # 原子节点（逻辑组件）


@dataclass
class AgentNodeDefinition:
    """智能体节点定义"""
    node_type_id: str          # 唯一节点类型ID
    name: str                   # 显示名称
    description: str            # 描述
    category: AgentCategory     # 所属分类
    cluster_id: Optional[str]   # 所属集群ID
    icon: str = "🤖"            # 图标
    color: str = "#713eff"      # 节点颜色
    
    # 节点类型和层级
    node_type: NodeType = NodeType.BASIC_AGENT  # 节点类型
    allowed_levels: List[NodeLevel] = field(default_factory=lambda: [NodeLevel.ALL])  # 可用层级
    
    # 是否支持子工作流
    supports_sub_workflow: bool = False
    
    # 执行引脚方向声明（前端渲染唯一真相源）
    has_execution_in: bool = True    # 是否有执行输入引脚
    has_execution_out: bool = True   # 是否有执行输出引脚
    qc_retry_in: bool = False
    qc_retry_out: bool = False
    execution_out_labels: List[str] = field(default_factory=list)

    # 引脚版本（变更时递增，画布加载时对比检测不一致）
    pin_version: int = 1

    # 输入输出端口
    input_ports: List[PortDefinition] = field(default_factory=list)
    output_ports: List[PortDefinition] = field(default_factory=list)
    
    # 配置参数
    config_schema: List[ConfigField] = field(default_factory=list)
    
    # 执行器引用（v1.1 废弃：运行时不再通过 executor_class/executor_func 分发）
    # 保留字段仅用于注册自描述，实际执行统一走 NODE_TYPE_HANDLERS
    # 参见 SSOT: docs/platform/TAIJI_ENGINE_EXECUTION_CONTRACT.md §9
    executor_class: Optional[Type] = None
    executor_func: Optional[Callable] = None

    design_doc: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """转换为前端可用的字典格式（统一 Port 模型）"""
        inputs = []
        outputs = []
        input_channel_counts: Dict[str, int] = {}
        output_channel_counts: Dict[str, int] = {}

        # Execution inputs
        if self.has_execution_in:
            inputs.append({"id": "execution-in-default", "type": "execution", "direction": "input", "branch": "default", "label": "执行"})
        if self.qc_retry_in:
            inputs.append({"id": "execution-in-qc-retry", "type": "execution", "direction": "input", "branch": "qc_retry", "label": "质检打回"})

        # Execution outputs
        default_exec_labels = list(self.execution_out_labels or [])
        if not default_exec_labels and self.has_execution_out:
            default_exec_labels = ["执行"]
        if default_exec_labels:
            for idx, label in enumerate(default_exec_labels):
                outputs.append({"id": f"execution-out-{idx}", "type": "execution", "direction": "output", "branch": "default", "label": label})
        if self.qc_retry_out:
            outputs.append({"id": "execution-out-qc-retry", "type": "execution", "direction": "output", "branch": "qc_retry", "label": "质检打回"})

        # Data inputs
        for p in self.input_ports:
            normalized_type = normalize_canvas_port_type(p.port_type).value
            channel_index = input_channel_counts.get(normalized_type, 0)
            inputs.append(p.to_unified_dict("input", channel_index))
            input_channel_counts[normalized_type] = channel_index + 1

        # Data outputs
        for p in self.output_ports:
            normalized_type = normalize_canvas_port_type(p.port_type).value
            channel_index = output_channel_counts.get(normalized_type, 0)
            outputs.append(p.to_unified_dict("output", channel_index))
            output_channel_counts[normalized_type] = channel_index + 1

        return {
            "nodeTypeId": self.node_type_id,
            "name": self.name,
            "description": self.description,
            "category": self.category.value,
            "clusterId": self.cluster_id,
            "icon": self.icon,
            "color": self.color,
            "nodeType": self.node_type.value,
            "allowedLevels": [l.value for l in self.allowed_levels],
            "supportsSubWorkflow": self.supports_sub_workflow,
            "inputs": inputs,
            "outputs": outputs,
            "configSchema": [c.to_dict() for c in self.config_schema],
            "pinVersion": self.pin_version,
        }


class AgentRegistry:
    """智能体节点注册表 - 单例模式"""
    
    _instance = None
    _registry: Dict[str, AgentNodeDefinition] = {}
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._registry = {}
        return cls._instance
    
    def register(self, node_def: AgentNodeDefinition) -> None:
        """注册一个智能体节点"""
        if node_def.node_type_id in self._registry:
            logger.warning(f"Node type '{node_def.node_type_id}' already registered, overwriting.")
        
        self._registry[node_def.node_type_id] = node_def
        logger.info(f"Registered agent node: {node_def.node_type_id} ({node_def.name})")
    
    def unregister(self, node_type_id: str) -> bool:
        """取消注册一个智能体节点"""
        if node_type_id in self._registry:
            del self._registry[node_type_id]
            return True
        return False
    
    def get(self, node_type_id: str) -> Optional[AgentNodeDefinition]:
        """获取指定的节点定义"""
        return self._registry.get(node_type_id)
    
    def get_all(self) -> List[AgentNodeDefinition]:
        """获取所有已注册的节点"""
        return list(self._registry.values())
    
    def get_by_category(self, category: AgentCategory) -> List[AgentNodeDefinition]:
        """按分类获取节点"""
        return [n for n in self._registry.values() if n.category == category]
    
    def get_by_cluster(self, cluster_id: str) -> List[AgentNodeDefinition]:
        """按集群获取节点"""
        return [n for n in self._registry.values() if n.cluster_id == cluster_id]
    
    def to_dict_list(self) -> List[Dict[str, Any]]:
        """将所有节点转换为字典列表"""
        return [node.to_dict() for node in self._registry.values()]
    
    def get_grouped_by_category(self) -> Dict[str, List[Dict[str, Any]]]:
        """按分类分组返回节点"""
        grouped = {}
        for node in self._registry.values():
            category = node.category.value
            if category not in grouped:
                grouped[category] = []
            grouped[category].append(node.to_dict())
        return grouped
    
    def clear(self) -> None:
        """清空注册表"""
        self._registry.clear()


# 全局注册表实例
agent_registry = AgentRegistry()


def register_agent(
    node_type_id: str,
    name: str,
    description: str,
    category: AgentCategory,
    cluster_id: Optional[str] = None,
    icon: str = "🤖",
    color: str = "#713eff",
    node_type: NodeType = NodeType.BASIC_AGENT,
    allowed_levels: Optional[List[NodeLevel]] = None,
    supports_sub_workflow: bool = False,
    input_ports: Optional[List[PortDefinition]] = None,
    output_ports: Optional[List[PortDefinition]] = None,
    config_schema: Optional[List[ConfigField]] = None,
    executor_class: Optional[Type] = None,
    executor_func: Optional[Callable] = None,
    has_execution_in: bool = True,
    has_execution_out: bool = True,
    qc_retry_in: bool = False,
    qc_retry_out: bool = False,
    execution_out_labels: Optional[List[str]] = None,
    design_doc: Optional[str] = None,
) -> AgentNodeDefinition:
    """
    便捷函数：注册一个智能体节点
    
    Args:
        node_type_id: 唯一节点类型ID
        name: 显示名称
        description: 描述
        category: 所属分类
        cluster_id: 所属集群ID
        icon: 图标
        color: 节点颜色
        node_type: 节点类型（CLUSTER/COMPOSITE_AGENT/BASIC_AGENT/ATOMIC）
        allowed_levels: 可用层级列表
        supports_sub_workflow: 是否支持子工作流
        input_ports: 输入端口列表
        output_ports: 输出端口列表
        config_schema: 配置参数模型
        executor_class: 执行器类
        executor_func: 执行器函数
    
    Returns:
        注册的节点定义
    """
    node_def = AgentNodeDefinition(
        node_type_id=node_type_id,
        name=name,
        description=description,
        category=category,
        cluster_id=cluster_id,
        icon=icon,
        color=color,
        node_type=node_type,
        allowed_levels=allowed_levels or [NodeLevel.ALL],
        supports_sub_workflow=supports_sub_workflow,
        input_ports=input_ports or [],
        output_ports=output_ports or [],
        config_schema=config_schema or [],
        executor_class=executor_class,
        executor_func=executor_func,
        has_execution_in=has_execution_in,
        has_execution_out=has_execution_out,
        qc_retry_in=qc_retry_in,
        qc_retry_out=qc_retry_out,
        execution_out_labels=execution_out_labels or [],
        design_doc=design_doc,
    )
    
    agent_registry.register(node_def)
    return node_def


def get_registry() -> AgentRegistry:
    """获取全局注册表实例"""
    return agent_registry


# ============================================================
# 预定义的配置字段模板
# ============================================================

def create_temperature_field(default: float = 0.7) -> ConfigField:
    """创建温度配置字段"""
    return ConfigField(
        name="temperature",
        field_type="number",
        label="创造性温度",
        default=default,
        description="控制输出的随机性，0-2之间",
        min_value=0,
        max_value=2,
    )


def create_max_tokens_field(default: int = 2000) -> ConfigField:
    """创建最大token数配置字段"""
    return ConfigField(
        name="max_tokens",
        field_type="number",
        label="最大Token数",
        default=default,
        description="生成内容的最大长度",
        min_value=100,
        max_value=8000,
    )


def create_model_select_field(default: str = "gpt-4") -> ConfigField:
    """创建模型选择配置字段"""
    return ConfigField(
        name="model",
        field_type="select",
        label="AI模型",
        default=default,
        options=[
            {"value": "gpt-4", "label": "GPT-4"},
            {"value": "gpt-3.5-turbo", "label": "GPT-3.5 Turbo"},
            {"value": "claude-3", "label": "Claude 3"},
        ],
    )


def create_prompt_field(default: str = "") -> ConfigField:
    """创建提示词配置字段"""
    return ConfigField(
        name="prompt",
        field_type="textarea",
        label="提示词模板",
        default=default,
        description="使用 {input} 作为输入占位符",
    )


def create_quality_threshold_field(default: float = 0.8) -> ConfigField:
    """创建质检阈值配置字段"""
    return ConfigField(
        name="quality_threshold",
        field_type="number",
        label="质检阈值",
        default=default,
        description="质检通过的最低分数，0-1之间",
        min_value=0,
        max_value=1,
    )


def create_style_preset_field(default: str = "realistic") -> ConfigField:
    """创建风格预设配置字段"""
    return ConfigField(
        name="style_preset",
        field_type="select",
        label="风格预设",
        default=default,
        options=[
            {"value": "realistic", "label": "写实风格"},
            {"value": "anime", "label": "动漫风格"},
            {"value": "cartoon", "label": "卡通风格"},
            {"value": "cinematic", "label": "电影风格"},
            {"value": "artistic", "label": "艺术风格"},
        ],
    )


# ============================================================
# API 配置字段（用于工作流与 API Gateway 集成）
# ============================================================

def create_api_config_field(
    service_type: str,
    label: str = "API 配置",
    required: bool = True
) -> ConfigField:
    """
    创建 API 配置选择字段
    
    工作流节点通过此字段引用 API 配置中心中的配置，
    执行时使用对应的 API 密钥、端点等信息调用真实 API。
    
    Args:
        service_type: 服务类型，用于过滤可用配置
                      支持: llm, image, video, music, tts, sfx, 
                            image_qc, video_qc, audio_qc
        label: 显示标签
        required: 是否必填
    
    Returns:
        ConfigField 对象
    """
    return ConfigField(
        name="api_config_id",
        field_type="api_config_select",  # 特殊类型，前端需识别并动态加载选项
        label=label,
        default=None,
        description=f"选择 {label} (类型: {service_type})，配置管理页面可添加新配置",
        required=required,
        options=[
            # options 为空，前端会根据 service_type 动态加载
            {"service_type": service_type}
        ],
    )


def create_llm_api_config_field(required: bool = True) -> ConfigField:
    """创建 LLM API 配置选择字段"""
    return create_api_config_field(
        service_type="llm",
        label="LLM 大模型配置",
        required=required,
    )


def create_image_api_config_field(required: bool = True) -> ConfigField:
    """创建图片生成 API 配置选择字段"""
    return create_api_config_field(
        service_type="image",
        label="图片生成 API 配置",
        required=required,
    )


def create_video_api_config_field(required: bool = True) -> ConfigField:
    """创建视频生成 API 配置选择字段"""
    return create_api_config_field(
        service_type="video",
        label="视频生成 API 配置",
        required=required,
    )


def create_audio_api_config_field(service_type: str = "tts", required: bool = True) -> ConfigField:
    """
    创建音频 API 配置选择字段
    
    Args:
        service_type: 音频服务类型 (tts, music, sfx)
        required: 是否必填
    """
    type_labels = {
        "tts": "语音合成",
        "music": "音乐生成",
        "sfx": "音效生成",
    }
    return create_api_config_field(
        service_type=service_type,
        label=f"{type_labels.get(service_type, '音频')} API 配置",
        required=required,
    )


def create_qc_api_config_field(qc_type: str = "image_qc", required: bool = False) -> ConfigField:
    """
    创建质检 API 配置选择字段
    
    Args:
        qc_type: 质检类型 (image_qc, video_qc, audio_qc)
        required: 是否必填
    """
    type_labels = {
        "image_qc": "图像质检",
        "video_qc": "视频质检",
        "audio_qc": "音频质检",
    }
    return create_api_config_field(
        service_type=qc_type,
        label=f"{type_labels.get(qc_type, '质检')} API 配置",
        required=required,
    )
