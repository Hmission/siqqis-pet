"""
原子节点（逻辑组件）注册

这些是系统内置的、不可再分的能力单元，可在复合智能体内部使用。
包括：HTTP请求、条件判断、数据提取、脚本执行、日志记录等。
"""

import logging
import json
import asyncio
import httpx
from typing import Dict, Any

from agents.agent_registry import (
    get_registry,
    AgentNodeDefinition,
    AgentCategory,
    PortType,
    PortDefinition,
    ConfigField,
    NodeType,
    NodeLevel,
)

logger = logging.getLogger(__name__)


async def execute_http_request(input_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    执行 HTTP 请求节点
    
    Args:
        input_data: 包含以下字段：
            - config: 节点配置（method, timeout, retry_count）
            - url: 请求URL（从 data-in-0 或 url 输入引脚获取）
            - body: 请求体（从 data-in-1 或 body 输入引脚获取，JSON文本字符串）
            - headers: 请求头（从 data-in-2 或 headers 输入引脚获取，JSON文本字符串）
    
    Returns:
        包含以下字段的字典：
            - response: 响应数据（JSON文本字符串）
            - status_code: 状态码（文本）
            - error: 错误信息（如有）
    """
    config = input_data.get("config", {})
    method = config.get("method", "GET").upper()
    timeout_sec = float(config.get("timeout", 30))
    retry_count = int(config.get("retry_count", 0))
    
    url = None
    url_value = input_data.get("url")
    
    # 从值中提取URL字符串
    if url_value:
        if isinstance(url_value, str):
            url = url_value.strip()
        elif isinstance(url_value, dict):
            url = str(url_value.get("url", "")).strip()
        else:
            # 其他类型转为字符串
            url = str(url_value).strip()
    
    # 优先级2：从config中获取URL默认值
    if not url:
        url = config.get("url", "").strip()
    
    if not url:
        return {
            "error": "缺少请求URL（url），请检查上游节点是否已连接并输出URL",
            "status_code": "400",
            "response": ""
        }
    
    body = None
    body_value = input_data.get("body")
    
    if body_value:
        # 从值中提取body
        if isinstance(body_value, str):
            try:
                body = json.loads(body_value)
            except json.JSONDecodeError:
                # 如果不是有效的JSON，作为纯文本处理
                body = body_value
        elif isinstance(body_value, dict):
            # 如果是字典，直接使用
            body = body_value
        else:
            # 其他类型转为字符串后尝试解析
            body_str = str(body_value)
            try:
                body = json.loads(body_str)
            except json.JSONDecodeError:
                body = body_str
    
    headers = {"Content-Type": "application/json"}
    headers_value = input_data.get("headers")
    
    if headers_value:
        # 从值中提取headers
        if isinstance(headers_value, str):
            try:
                custom_headers = json.loads(headers_value)
                if isinstance(custom_headers, dict):
                    headers.update(custom_headers)
            except json.JSONDecodeError:
                logger.warning(f"[execute_http_request] Invalid headers JSON: {headers_value}")
        elif isinstance(headers_value, dict):
            headers.update(headers_value)
        else:
            # 其他类型转为字符串后尝试解析
            headers_str = str(headers_value)
            try:
                custom_headers = json.loads(headers_str)
                if isinstance(custom_headers, dict):
                    headers.update(custom_headers)
            except json.JSONDecodeError:
                logger.warning(f"[execute_http_request] Invalid headers format: {headers_str}")
    
    # 执行 HTTP 请求（支持重试）
    timeout = httpx.Timeout(timeout_sec, connect=10.0)
    last_error = None
    
    for attempt in range(retry_count + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                # 根据方法选择请求方式
                if method == "GET":
                    response = await client.get(url, headers=headers)
                elif method == "POST":
                    response = await client.post(url, headers=headers, json=body if body else None)
                elif method == "PUT":
                    response = await client.put(url, headers=headers, json=body if body else None)
                elif method == "DELETE":
                    response = await client.delete(url, headers=headers)
                elif method == "PATCH":
                    response = await client.patch(url, headers=headers, json=body if body else None)
                else:
                    return {
                        "error": f"不支持的HTTP方法: {method}",
                        "status_code": "400",
                        "response": ""
                    }
                
                # 尝试解析响应为JSON，如果失败则作为文本
                try:
                    response_data = response.json()
                    response_text = json.dumps(response_data, ensure_ascii=False)
                except (json.JSONDecodeError, ValueError):
                    response_text = response.text
                
                return {
                    "response": response_text,
                    "status_code": str(response.status_code),
                    "error": None
                }
                
        except httpx.TimeoutException as e:
            last_error = f"请求超时: {str(e)}"
            if attempt < retry_count:
                logger.warning(f"[execute_http_request] 请求超时，重试 {attempt + 1}/{retry_count}")
                await asyncio.sleep(2 ** attempt)  # 指数退避
                continue
        except httpx.HTTPStatusError as e:
            last_error = f"HTTP错误 {e.response.status_code}: {e.response.text[:200]}"
            # 4xx 错误不重试，5xx 错误可以重试
            if e.response.status_code >= 500 and attempt < retry_count:
                logger.warning(f"[execute_http_request] 服务器错误，重试 {attempt + 1}/{retry_count}")
                await asyncio.sleep(2 ** attempt)
                continue
            else:
                # 返回错误响应（即使是4xx也返回，让用户知道）
                try:
                    error_data = e.response.json()
                    error_text = json.dumps(error_data, ensure_ascii=False)
                except (json.JSONDecodeError, ValueError, AttributeError):
                    error_text = e.response.text
                return {
                    "response": error_text,
                    "status_code": str(e.response.status_code),
                    "error": last_error
                }
        except Exception as e:
            last_error = f"请求失败: {str(e)}"
            if attempt < retry_count:
                logger.warning(f"[execute_http_request] 请求失败，重试 {attempt + 1}/{retry_count}: {last_error}")
                await asyncio.sleep(2 ** attempt)
                continue
    
    # 所有重试都失败
    return {
        "error": last_error or "请求失败",
        "status_code": "500",
        "response": ""
    }


def register_atomic_nodes():
    """注册所有原子节点（逻辑组件）"""
    registry = get_registry()
    
    # ============================================================
    # 输入输出组件 (IO)
    # ============================================================
    
    # HTTP 请求节点
    registry.register(AgentNodeDefinition(
        node_type_id="http_request",
        name="HTTP请求",
        description="发送HTTP请求调用外部API",
        category=AgentCategory.IO,
        cluster_id=None,
        icon="🌐",
        color="#1890ff",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "请求URL", required=True, semantic_name="url"),
            PortDefinition("dataIn", PortType.DATA, "请求体（JSON文本）", required=False, semantic_name="body"),
            PortDefinition("dataIn", PortType.DATA, "请求头（JSON文本）", required=False, semantic_name="headers"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "响应数据（JSON文本）", semantic_name="response"),
            PortDefinition("dataOut", PortType.DATA, "状态码", semantic_name="status_code"),
            PortDefinition("dataOut", PortType.DATA, "错误信息", semantic_name="error"),
        ],
        config_schema=[
            ConfigField("method", "select", "请求方法", default="GET", options=[
                {"value": "GET", "label": "GET"},
                {"value": "POST", "label": "POST"},
                {"value": "PUT", "label": "PUT"},
                {"value": "DELETE", "label": "DELETE"},
                {"value": "PATCH", "label": "PATCH"},
            ]),
            ConfigField("timeout", "number", "超时时间(秒)", default=30, min_value=1, max_value=300),
            ConfigField("retry_count", "number", "重试次数", default=0, min_value=0, max_value=5),
        ],
        executor_func=execute_http_request,  # 使用真实HTTP请求执行器
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    ))
    
    # 文件读取节点
    registry.register(AgentNodeDefinition(
        node_type_id="file_read",
        name="文件读取",
        description="读取本地或远程文件内容",
        category=AgentCategory.IO,
        cluster_id=None,
        icon="📄",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "文件路径", required=True, semantic_name="path"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "文件内容", semantic_name="content"),
            PortDefinition("dataOut", PortType.DATA, "错误信息", semantic_name="error"),
        ],
        config_schema=[
            ConfigField("encoding", "select", "编码格式", default="utf-8", options=[
                {"value": "utf-8", "label": "UTF-8"},
                {"value": "gbk", "label": "GBK"},
                {"value": "ascii", "label": "ASCII"},
            ]),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    ))
    
    # 文件写入节点
    registry.register(AgentNodeDefinition(
        node_type_id="file_write",
        name="文件写入",
        description="将内容写入文件",
        category=AgentCategory.IO,
        cluster_id=None,
        icon="💾",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "文件路径", required=True, semantic_name="path"),
            PortDefinition("dataIn", PortType.DATA, "写入内容", required=True, semantic_name="content"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "是否成功", semantic_name="success"),
            PortDefinition("dataOut", PortType.DATA, "错误信息", semantic_name="error"),
        ],
        config_schema=[
            ConfigField("mode", "select", "写入模式", default="overwrite", options=[
                {"value": "overwrite", "label": "覆盖"},
                {"value": "append", "label": "追加"},
            ]),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 逻辑控制组件 (Logic)
    # ============================================================
    
    # 条件判断节点
    registry.register(AgentNodeDefinition(
        node_type_id="condition",
        name="条件判断",
        description="根据条件判断执行不同分支",
        category=AgentCategory.LOGIC,
        cluster_id=None,
        icon="🔀",
        color="#fa8c16",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "输入数据", required=True, semantic_name="input"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "条件为真时输出", semantic_name="true_branch"),
            PortDefinition("dataOut", PortType.DATA, "条件为假时输出", semantic_name="false_branch"),
        ],
        config_schema=[
            ConfigField("condition_type", "select", "条件类型", default="equals", options=[
                {"value": "equals", "label": "等于"},
                {"value": "not_equals", "label": "不等于"},
                {"value": "greater_than", "label": "大于"},
                {"value": "less_than", "label": "小于"},
                {"value": "contains", "label": "包含"},
                {"value": "not_contains", "label": "不包含"},
                {"value": "is_empty", "label": "为空"},
                {"value": "is_not_empty", "label": "不为空"},
                {"value": "regex_match", "label": "正则匹配"},
                {"value": "expression", "label": "自定义表达式"},
            ]),
            ConfigField("field_path", "string", "字段路径", default="", description="使用点分路径如 data.result.status"),
            ConfigField("compare_value", "string", "比较值", default=""),
            ConfigField("expression", "textarea", "自定义表达式", default="", description="JavaScript表达式，如: input.score > 80"),
        ],
        design_doc="docs/pipeline/CONDITIONAL_PIPELINE_VERIFICATION.md",
    ))
    
    # 循环节点
    registry.register(AgentNodeDefinition(
        node_type_id="loop",
        name="循环",
        description="遍历数组或对象的每个元素",
        category=AgentCategory.LOGIC,
        cluster_id=None,
        icon="🔄",
        color="#fa8c16",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "待遍历的数组", required=True, semantic_name="items"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "当前元素", semantic_name="item"),
            PortDefinition("dataOut", PortType.DATA, "当前索引", semantic_name="index"),
            PortDefinition("dataOut", PortType.DATA, "所有结果", semantic_name="completed"),
        ],
        config_schema=[
            ConfigField("max_iterations", "number", "最大迭代次数", default=100, min_value=1, max_value=10000),
            ConfigField("parallel", "boolean", "是否并行执行", default=False),
        ],
        design_doc="docs/platform/SIQQIS_SELF_PROGRAMMING_LOOP_PLAN.md",
    ))
    
    # 延迟节点
    registry.register(AgentNodeDefinition(
        node_type_id="delay",
        name="延迟",
        description="等待指定时间后继续执行",
        category=AgentCategory.LOGIC,
        cluster_id=None,
        icon="⏱️",
        color="#fa8c16",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "透传数据", required=False, semantic_name="input"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "透传数据", semantic_name="output"),
        ],
        config_schema=[
            ConfigField("delay_ms", "number", "延迟毫秒数", default=1000, min_value=0, max_value=60000),
        ],
        design_doc="docs/workflow_studio/CONTROL_FLOW_NODES_DESIGN.md",
    ))
    
    # 并行执行节点
    registry.register(AgentNodeDefinition(
        node_type_id="parallel",
        name="并行执行",
        description="同时执行多个分支",
        category=AgentCategory.LOGIC,
        cluster_id=None,
        icon="⚡",
        color="#fa8c16",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "输入数据", required=True, semantic_name="input"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "分支1", semantic_name="branch_1"),
            PortDefinition("dataOut", PortType.DATA, "分支2", semantic_name="branch_2"),
            PortDefinition("dataOut", PortType.DATA, "分支3", semantic_name="branch_3"),
        ],
        config_schema=[
            ConfigField("wait_all", "boolean", "等待所有分支完成", default=True),
        ],
        design_doc="docs/workflow_studio/AGENT_DRILL_SAVE_PARALLEL_PLANNING.md",
    ))
    
    # ============================================================
    # 数据处理组件 (Data)
    # ============================================================
    
    # 数据提取节点
    registry.register(AgentNodeDefinition(
        node_type_id="data_extract",
        name="数据提取",
        description="从JSON数据中提取指定字段",
        category=AgentCategory.DATA,
        cluster_id=None,
        icon="📊",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "输入数据", required=True, semantic_name="data"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "提取结果", semantic_name="result"),
        ],
        config_schema=[
            ConfigField("path", "string", "JSONPath路径", default="$", description="如: $.data.items[0].name"),
            ConfigField("default_value", "string", "默认值", default="null", description="提取失败时的默认值"),
        ],
        design_doc="docs/workflow_studio/DATA_VARIABLE_NODES_DESIGN.md",
    ))
    
    # 数据转换节点
    registry.register(AgentNodeDefinition(
        node_type_id="data_transform",
        name="数据转换",
        description="转换数据格式或结构",
        category=AgentCategory.DATA,
        cluster_id=None,
        icon="🔧",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "输入数据", required=True, semantic_name="input"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "转换结果", semantic_name="output"),
        ],
        config_schema=[
            ConfigField("transform_type", "select", "转换类型", default="json_to_string", options=[
                {"value": "json_to_string", "label": "JSON转字符串"},
                {"value": "string_to_json", "label": "字符串转JSON"},
                {"value": "to_uppercase", "label": "转大写"},
                {"value": "to_lowercase", "label": "转小写"},
                {"value": "trim", "label": "去除空白"},
                {"value": "template", "label": "模板替换"},
            ]),
            ConfigField("template", "textarea", "模板字符串", default="", description="使用 {{field}} 引用字段"),
        ],
        design_doc="docs/workflow_studio/DATA_VARIABLE_NODES_DESIGN.md",
    ))
    
    # 变量设置节点
    registry.register(AgentNodeDefinition(
        node_type_id="set_variable",
        name="设置变量",
        description="设置工作流上下文变量",
        category=AgentCategory.DATA,
        cluster_id=None,
        icon="📝",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "变量值", required=True, semantic_name="value"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "透传值", semantic_name="output"),
        ],
        config_schema=[
            ConfigField("variable_name", "string", "变量名", default="my_var", required=True),
            ConfigField("scope", "select", "作用域", default="workflow", options=[
                {"value": "workflow", "label": "工作流全局"},
                {"value": "node", "label": "当前节点"},
            ]),
        ],
        design_doc="docs/workflow_studio/DATA_VARIABLE_NODES_DESIGN.md",
    ))
    
    # 变量获取节点
    registry.register(AgentNodeDefinition(
        node_type_id="get_variable",
        name="获取变量",
        description="获取工作流上下文变量",
        category=AgentCategory.DATA,
        cluster_id=None,
        icon="📖",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "变量值", semantic_name="value"),
        ],
        config_schema=[
            ConfigField("variable_name", "string", "变量名", default="my_var", required=True),
        ],
        design_doc="docs/workflow_studio/DATA_VARIABLE_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 系统组件 (System)
    # ============================================================
    
    # 日志记录节点
    registry.register(AgentNodeDefinition(
        node_type_id="logger",
        name="日志记录",
        description="记录日志信息用于调试",
        category=AgentCategory.SYSTEM,
        cluster_id=None,
        icon="📋",
        color="#8c8c8c",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "日志内容", required=True, semantic_name="message"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "透传数据", semantic_name="output"),
        ],
        config_schema=[
            ConfigField("log_level", "select", "日志级别", default="info", options=[
                {"value": "debug", "label": "DEBUG"},
                {"value": "info", "label": "INFO"},
                {"value": "warning", "label": "WARNING"},
                {"value": "error", "label": "ERROR"},
            ]),
            ConfigField("prefix", "string", "日志前缀", default="[Node]"),
        ],
        design_doc="docs/editing/EDITING_DEBUG_LOGGER_CLEANUP.md",
    ))
    
    # 错误处理节点
    registry.register(AgentNodeDefinition(
        node_type_id="error_handler",
        name="错误处理",
        description="捕获和处理上游错误",
        category=AgentCategory.SYSTEM,
        cluster_id=None,
        icon="🛡️",
        color="#ff4d4f",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "输入数据", required=True, semantic_name="input"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "成功时输出", semantic_name="success"),
            PortDefinition("dataOut", PortType.DATA, "错误时输出", semantic_name="error"),
        ],
        config_schema=[
            ConfigField("on_error", "select", "错误处理策略", default="catch", options=[
                {"value": "catch", "label": "捕获错误继续"},
                {"value": "retry", "label": "重试"},
                {"value": "fallback", "label": "使用默认值"},
                {"value": "throw", "label": "向上抛出"},
            ]),
            ConfigField("fallback_value", "textarea", "默认值(JSON)", default="{}"),
            ConfigField("retry_count", "number", "重试次数", default=3, min_value=1, max_value=10),
        ],
        design_doc="docs/platform/GOVERNANCE_SCRIPTS_IMPROVEMENT_ANALYSIS.md",
    ))
    
    # 脚本执行节点
    registry.register(AgentNodeDefinition(
        node_type_id="script",
        name="脚本执行",
        description="执行自定义JavaScript脚本",
        category=AgentCategory.SYSTEM,
        cluster_id=None,
        icon="💻",
        color="#eb2f96",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "输入数据", required=False, semantic_name="input"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "执行结果", semantic_name="result"),
            PortDefinition("dataOut", PortType.DATA, "错误信息", semantic_name="error"),
        ],
        config_schema=[
            ConfigField("script", "textarea", "脚本代码", default="// input 变量包含输入数据\nreturn input;", description="JavaScript代码，使用return返回结果"),
            ConfigField("timeout", "number", "执行超时(秒)", default=30, min_value=1, max_value=300),
        ],
        design_doc=".cursor/rules/self-description.mdc",
    ))
    
    # 通知节点
    registry.register(AgentNodeDefinition(
        node_type_id="notification",
        name="发送通知",
        description="发送通知消息（邮件/钉钉/webhook等）",
        category=AgentCategory.SYSTEM,
        cluster_id=None,
        icon="🔔",
        color="#faad14",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "通知内容", required=True, semantic_name="message"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "是否成功", semantic_name="success"),
        ],
        config_schema=[
            ConfigField("channel", "select", "通知渠道", default="log", options=[
                {"value": "log", "label": "仅记录日志"},
                {"value": "webhook", "label": "Webhook"},
                {"value": "email", "label": "邮件"},
            ]),
            ConfigField("webhook_url", "string", "Webhook URL", default=""),
            ConfigField("email_to", "string", "收件人邮箱", default=""),
        ],
        design_doc="docs/workflow_studio/CONTROL_FLOW_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 复合智能体模板
    # ============================================================
    
    # ============================================================
    # 通用智能体（壳子节点，标准4通道数据端口）
    # ============================================================
    registry.register(AgentNodeDefinition(
        node_type_id="composite_custom",
        name="通用智能体",
        description="纯壳子智能体，双击进入内部画布编排API节点。外部引脚由内部入出参节点动态决定。",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id=None,
        icon="🤖",
        color="#722ed1",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "数据"),
            PortDefinition("imageIn", PortType.IMAGE, "图像"),
            PortDefinition("audioIn", PortType.AUDIO, "音频"),
            PortDefinition("videoIn", PortType.VIDEO, "视频"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "数据"),
            PortDefinition("imageOut", PortType.IMAGE, "图像"),
            PortDefinition("audioOut", PortType.AUDIO, "音频"),
            PortDefinition("videoOut", PortType.VIDEO, "视频"),
        ],
        config_schema=[
            ConfigField("name", "string", "智能体名称", default="我的智能体"),
            ConfigField("description", "textarea", "智能体描述", default=""),
        ],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/debug/PIN_LOSS_ROOT_CAUSE_REPORT.md",
    ))

    # ============================================================
    # 通用智能体集群（壳子节点，标准4通道数据端口）
    # ============================================================
    registry.register(AgentNodeDefinition(
        node_type_id="generic_cluster",
        name="通用智能体集群",
        description="纯壳子集群，双击进入内部画布编排智能体。外部引脚由内部入出参节点动态决定。",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id=None,
        icon="🏗️",
        color="#1890ff",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "数据"),
            PortDefinition("imageIn", PortType.IMAGE, "图像"),
            PortDefinition("audioIn", PortType.AUDIO, "音频"),
            PortDefinition("videoIn", PortType.VIDEO, "视频"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "数据"),
            PortDefinition("imageOut", PortType.IMAGE, "图像"),
            PortDefinition("audioOut", PortType.AUDIO, "音频"),
            PortDefinition("videoOut", PortType.VIDEO, "视频"),
        ],
        config_schema=[
            ConfigField("name", "string", "集群名称", default="我的集群"),
            ConfigField("description", "textarea", "集群描述", default=""),
        ],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DOMAIN_CLUSTER_NODES_DESIGN.md",
    ))
    
    logger.debug("Registered atomic nodes (logic components)")


# 自动注册
register_atomic_nodes()
