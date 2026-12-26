"""
已发布工作流注册模块

将画布编排的工作流发布为可调用的集群，使其具有与六大固定集群相同的接口。
"""

from typing import Dict, Any, List, Optional
import asyncio
from datetime import datetime

from agents.agent_registry import (
    agent_registry,
    register_agent,
    AgentCategory,
    PortDefinition,
    PortType,
    ConfigField,
    AgentNodeDefinition,
)
from agents.clusters.base_cluster import BaseAgentCluster, ClusterResult, ClusterStepLog, StepType, StepStatus

import logging
logger = logging.getLogger(__name__)


class PublishedWorkflowCluster(BaseAgentCluster):
    """
    动态工作流集群
    
    封装已发布的工作流，使其拥有与固定集群相同的调用接口。
    """
    
    def __init__(self, cluster_id: str, workflow_data: Dict[str, Any], cluster_info: Dict[str, Any]):
        super().__init__(cluster_info.get('cluster_name', cluster_id), cluster_id=cluster_id)
        self.cluster_id = cluster_id
        self.cluster_name = cluster_info.get('cluster_name', cluster_id)
        self.workflow_data = workflow_data
        self.cluster_info = cluster_info
        self.nodes = workflow_data.get('nodes', [])
        self.edges = workflow_data.get('edges', [])
    
    @property
    def name(self) -> str:
        return self.cluster_name
    
    async def draft_generate(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        执行工作流的前半部分（草稿生成阶段）
        
        对于自定义工作流，执行前50%的节点作为草稿阶段。
        """
        total_nodes = len(self.nodes)
        draft_count = max(1, total_nodes // 2)
        
        # 获取执行顺序
        execution_order = self._get_execution_order()
        draft_nodes = execution_order[:draft_count]
        
        # 执行草稿节点
        context = {"input": input_data, "node_outputs": {}}
        
        for node in draft_nodes:
            node_result = await self._execute_node(node, context)
            context["node_outputs"][node['id']] = node_result
            context["input"] = node_result.get("output", {})
        
        return {
            "stage": "draft",
            "executed_nodes": [n['id'] for n in draft_nodes],
            "output": context.get("input", {}),
            "context": context,
        }
    
    async def draft_qc(self, draft_output: Dict[str, Any]) -> Dict[str, Any]:
        """草稿质检"""
        # 简单的质检逻辑
        has_output = bool(draft_output.get('output'))
        executed_count = len(draft_output.get('executed_nodes', []))
        
        score = 0.5
        if has_output:
            score += 0.3
        if executed_count > 0:
            score += 0.2
        
        return {
            "passed": score >= 0.7,
            "score": score,
            "issues": [] if score >= 0.7 else ["草稿输出不完整"],
            "stage": "draft_qc",
        }
    
    async def production_generate(self, draft_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        执行工作流的后半部分（生产阶段）
        """
        total_nodes = len(self.nodes)
        draft_count = max(1, total_nodes // 2)
        
        execution_order = self._get_execution_order()
        production_nodes = execution_order[draft_count:]
        
        # 从草稿上下文继续执行
        context = draft_output.get('context', {"input": draft_output.get('output', {}), "node_outputs": {}})
        
        for node in production_nodes:
            node_result = await self._execute_node(node, context)
            context["node_outputs"][node['id']] = node_result
            context["input"] = node_result.get("output", {})
        
        return {
            "stage": "production",
            "executed_nodes": [n['id'] for n in production_nodes],
            "output": context.get("input", {}),
            "all_outputs": context.get("node_outputs", {}),
        }
    
    async def production_qc(self, production_output: Dict[str, Any]) -> Dict[str, Any]:
        """生产质检"""
        has_output = bool(production_output.get('output'))
        all_outputs = production_output.get('all_outputs', {})
        
        score = 0.5
        if has_output:
            score += 0.3
        if len(all_outputs) > 0:
            score += 0.2
        
        return {
            "passed": score >= 0.8,
            "score": score,
            "issues": [] if score >= 0.8 else ["生产输出不完整"],
            "stage": "production_qc",
            "final_output": production_output.get('output', {}),
        }
    
    def _get_execution_order(self) -> List[Dict[str, Any]]:
        """获取节点执行顺序（拓扑排序）"""
        if not self.nodes:
            return []
        
        if not self.edges:
            return self.nodes
        
        node_map = {n['id']: n for n in self.nodes}
        in_degree = {n['id']: 0 for n in self.nodes}
        adjacency = {n['id']: [] for n in self.nodes}
        
        for edge in self.edges:
            source = edge.get('source')
            target = edge.get('target')
            if source in adjacency and target in in_degree:
                adjacency[source].append(target)
                in_degree[target] += 1
        
        queue = [nid for nid, degree in in_degree.items() if degree == 0]
        execution_order = []
        
        while queue:
            nid = queue.pop(0)
            if nid in node_map:
                execution_order.append(node_map[nid])
            
            for target in adjacency.get(nid, []):
                in_degree[target] -= 1
                if in_degree[target] == 0:
                    queue.append(target)
        
        # 添加剩余节点
        remaining = [n for n in self.nodes if n not in execution_order]
        execution_order.extend(remaining)
        
        return execution_order
    
    async def _execute_node(self, node: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
        """执行单个节点"""
        node_data = node.get('data', {})
        node_type_id = node_data.get('nodeTypeId')
        config = node_data.get('config', {})
        
        # 模拟节点执行
        await asyncio.sleep(0.1)
        
        input_data = context.get('input', {})
        
        return {
            "node_id": node['id'],
            "node_type_id": node_type_id,
            "output": {
                "processed": True,
                "input_received": bool(input_data),
                "config_applied": config,
            },
            "metadata": {
                "executed_at": datetime.now().isoformat(),
            }
        }


# 已发布工作流的运行时缓存
_published_clusters: Dict[str, PublishedWorkflowCluster] = {}


def _list_published_cluster_records() -> List[Dict[str, Any]]:
    from database.storage_bridge import storage

    records: List[Dict[str, Any]] = []
    for item in storage.list_published():
        if not isinstance(item, dict):
            continue
        if item.get("status", "active") != "active":
            continue
        records.append(item)
    return records


def register_published_workflow(
    cluster_id: str,
    workflow: Any,  # WorkflowDefinition
    cluster_info: Any,  # PublishedCluster
) -> None:
    """
    将已发布的工作流注册为可调用的集群
    
    Args:
        cluster_id: 集群ID
        workflow: 工作流定义
        cluster_info: 集群信息
    """
    # 转换为字典
    workflow_data = workflow.dict() if hasattr(workflow, 'dict') else workflow
    cluster_data = cluster_info.dict() if hasattr(cluster_info, 'dict') else cluster_info
    
    # 创建集群实例
    cluster_instance = PublishedWorkflowCluster(
        cluster_id=cluster_id,
        workflow_data=workflow_data,
        cluster_info=cluster_data,
    )
    
    # 缓存实例
    _published_clusters[cluster_id] = cluster_instance
    
    # 分析工作流的输入输出
    nodes = workflow_data.get('nodes', [])
    input_ports = []
    output_ports = []
    
    # 找到起始节点和结束节点
    edges = workflow_data.get('edges', [])
    targets = {e.get('target') for e in edges}
    sources = {e.get('source') for e in edges}
    
    # 起始节点：没有入边的节点
    start_nodes = [n for n in nodes if n['id'] not in targets]
    # 结束节点：没有出边的节点
    end_nodes = [n for n in nodes if n['id'] not in sources]
    
    # 从起始节点提取输入端口
    for node in start_nodes[:1]:  # 只取第一个起始节点
        node_data = node.get('data', {})
        for port in node_data.get('inputPorts', []):
            input_ports.append(PortDefinition(
                name=port.get('name', 'input'),
                port_type=PortType.DATA,
                description=port.get('description', ''),
                required=port.get('required', True),
            ))
    
    # 默认输入端口
    if not input_ports:
        input_ports = [
            PortDefinition("input_data", PortType.DATA, "工作流输入数据", required=True),
        ]
    
    # 从结束节点提取输出端口
    for node in end_nodes[-1:]:  # 只取最后一个结束节点
        node_data = node.get('data', {})
        for port in node_data.get('outputPorts', []):
            output_ports.append(PortDefinition(
                name=port.get('name', 'output'),
                port_type=PortType.DATA,
                description=port.get('description', ''),
            ))
    
    # 默认输出端口
    if not output_ports:
        output_ports = [
            PortDefinition("output_data", PortType.DATA, "工作流输出数据"),
        ]
    
    # 注册到智能体注册表
    register_agent(
        node_type_id=cluster_id,
        name=cluster_data.get('cluster_name', cluster_id),
        description=cluster_data.get('description', f"自定义工作流集群: {cluster_id}"),
        category=AgentCategory.UTILITY,  # 自定义集群归类为工具节点
        cluster_id=cluster_id,
        icon="🔧",
        color="#9254de",
        input_ports=input_ports,
        output_ports=output_ports,
        config_schema=[
            ConfigField(
                name="timeout",
                field_type="number",
                label="超时时间(秒)",
                default=workflow_data.get('timeout', 300),
                min_value=10,
                max_value=3600,
            ),
        ],
        executor_class=None,  # 使用自定义执行逻辑
        executor_func=lambda input_data: _execute_published_workflow(cluster_id, input_data),
    )
    
    logger.debug(f"Registered cluster: {cluster_id}")


def unregister_published_workflow(cluster_id: str) -> None:
    """取消注册已发布的工作流"""
    # 从缓存中移除
    if cluster_id in _published_clusters:
        del _published_clusters[cluster_id]
    
    # 从注册表中移除
    agent_registry.unregister(cluster_id)
    
    logger.debug(f"Unregistered cluster: {cluster_id}")


def get_published_cluster(cluster_id: str) -> Optional[PublishedWorkflowCluster]:
    """获取已发布的集群实例"""
    return _published_clusters.get(cluster_id)


async def _execute_published_workflow(cluster_id: str, input_data: Dict[str, Any]) -> Dict[str, Any]:
    """执行已发布的工作流"""
    cluster = _published_clusters.get(cluster_id)
    
    if not cluster:
        return {
            "error": f"Cluster {cluster_id} not found",
            "status": "failed",
        }
    
    try:
        # 使用标准的 A→AA→B→BB 流程执行
        result = await cluster.run(input_data)
        return result.to_dict() if hasattr(result, 'to_dict') else result
    except Exception as e:
        return {
            "error": str(e),
            "status": "failed",
        }


def load_all_published_clusters() -> None:
    """加载所有已发布的集群（服务启动时调用）"""
    from database.storage_bridge import storage

    for cluster_data in _list_published_cluster_records():
        try:
            # 通过 StorageBridge 加载源工作流（适配 PostgreSQL/JSON）
            workflow_id = cluster_data.get('source_workflow_id')
            if not workflow_id:
                continue
            workflow_data = storage.load_workflow(workflow_id)
            
            if workflow_data is not None:
                cluster_id = cluster_data.get('cluster_id')
                
                # 注册集群
                register_published_workflow(
                    cluster_id=cluster_id,
                    workflow=workflow_data,
                    cluster_info=cluster_data,
                )
        except Exception as e:
            logger.error("Error loading published cluster %s: %s", cluster_data.get("cluster_id"), e)
            continue


# 获取所有已发布集群供创编中心使用
def get_all_published_clusters_for_creative_center() -> List[Dict[str, Any]]:
    """获取所有已发布集群信息（供创编中心调用）"""
    clusters = []

    for cluster_data in _list_published_cluster_records():
        try:
            clusters.append({
                "cluster_id": cluster_data.get('cluster_id'),
                "name": cluster_data.get('cluster_name'),
                "description": cluster_data.get('description'),
                "category": cluster_data.get('category', 'custom'),
                "type": "custom",  # 标记为自定义集群
                "input_schema": cluster_data.get('input_schema', {}),
                "output_schema": cluster_data.get('output_schema', {}),
            })
        except Exception as e:
            logger.error("Error reading cluster %s: %s", cluster_data.get("cluster_id"), e)
            continue
    
    return clusters
