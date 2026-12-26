"""
模块契约层 (Contracts)

定义每个核心模块的输入/输出接口，类似画布节点的引脚定义。
模块间只通过契约通信，不直接依赖内部实现。

修改前置条件:
- 读取对应模块的 manifest.py 了解模块职责
修改约束:
- 契约只包含数据模型和 Protocol 接口，禁止包含业务逻辑
- 新增契约必须同时更新此 __init__.py 的 __all__
"""
from .workflow_engine import (
    ExecutionMode,
    ExecutionStatus,
    ExecuteWorkflowRequest,
    ExecuteWorkflowResponse,
    NodeExecutionResult,
    WorkflowEngineProtocol,
)
from .node_executor import (
    NodeExecutionRequest,
    NodeExecutionResponse,
    NodeExecutorProtocol,
)
from .workflow_context import (
    PortMapping,
    ContextSnapshot,
    WorkflowContextProtocol,
)
from .agent_registry import (
    PortType,
    PortDefinition,
    NodeDefinition,
    AgentRegistryProtocol,
)
from .api_gateway import (
    APIRequest,
    APIResponse,
    APIGatewayProtocol,
)
from .events import (
    EventType,
    MCPEvent,
    EventFilter,
    EventBusProtocol,
)
from .dispatch import (
    DispatchTaskStatus,
    DispatchTaskRequest,
    DispatchTaskResponse,
    DispatchStatusQuery,
    DispatchStatusResult,
    DispatchProtocol,
)
from .review import (
    ReviewSessionStatus,
    ReviewCheckpointInfo,
    ResumeRequest,
    ResumeResponse,
    ReviewHealthSnapshot,
    ReviewProtocol,
)
from .billing import (
    BillingGateRequest,
    BillingGateResult,
    BillingProtocol,
)
from .creative import (
    CreativeTaskStatus,
    CreativeQualityGateResult,
    CreativeTaskInfo,
    CreativeProtocol,
)
from .video import (
    VideoTaskStatus,
    VideoTaskRequest,
    VideoTaskResult,
    VideoProtocol,
)

__all__ = [
    # workflow_engine
    "ExecutionMode",
    "ExecutionStatus",
    "ExecuteWorkflowRequest",
    "ExecuteWorkflowResponse",
    "NodeExecutionResult",
    "WorkflowEngineProtocol",
    # node_executor
    "NodeExecutionRequest",
    "NodeExecutionResponse",
    "NodeExecutorProtocol",
    # workflow_context
    "PortMapping",
    "ContextSnapshot",
    "WorkflowContextProtocol",
    # agent_registry
    "PortType",
    "PortDefinition",
    "NodeDefinition",
    "AgentRegistryProtocol",
    # api_gateway
    "APIRequest",
    "APIResponse",
    "APIGatewayProtocol",
    # events
    "EventType",
    "MCPEvent",
    "EventFilter",
    "EventBusProtocol",
    # dispatch
    "DispatchTaskStatus",
    "DispatchTaskRequest",
    "DispatchTaskResponse",
    "DispatchStatusQuery",
    "DispatchStatusResult",
    "DispatchProtocol",
    # review
    "ReviewSessionStatus",
    "ReviewCheckpointInfo",
    "ResumeRequest",
    "ResumeResponse",
    "ReviewHealthSnapshot",
    "ReviewProtocol",
    # billing
    "BillingGateRequest",
    "BillingGateResult",
    "BillingProtocol",
    # creative
    "CreativeTaskStatus",
    "CreativeQualityGateResult",
    "CreativeTaskInfo",
    "CreativeProtocol",
    # video
    "VideoTaskStatus",
    "VideoTaskRequest",
    "VideoTaskResult",
    "VideoProtocol",
]
