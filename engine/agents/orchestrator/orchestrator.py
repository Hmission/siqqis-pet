"""
智能体编排引擎
负责按顺序执行智能体集群中的各个智能体，并传递上下文数据
"""

from typing import Dict, Any, Optional, List
import asyncio
import logging
from datetime import datetime

from .models import AgentCluster, AgentReference
from core.agent import BaseAgent, AgentStatus

logger = logging.getLogger(__name__)


class PipelineOrchestrator:
    """
    智能体编排引擎
    
    接收任务输入和集群配置，按顺序异步调用集群内的各个智能体，
    并传递上一个智能体的输出给下一个智能体。
    """
    
    def __init__(self, cluster: AgentCluster, agent_instances: Dict[str, BaseAgent]):
        """
        初始化编排引擎
        
        Args:
            cluster: 智能体集群配置
            agent_instances: 智能体实例字典，key为agent_id，value为BaseAgent实例
        """
        self.cluster = cluster
        self.agent_instances = agent_instances
        self.execution_log: List[Dict[str, Any]] = []
    
    async def execute(
        self,
        task_input: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        执行智能体集群
        
        Args:
            task_input: 任务输入数据
            context: 可选的上下文数据，会合并到每个智能体的task_context中
            
        Returns:
            包含最终结果和执行日志的字典：
            - result: 最后一个智能体的输出
            - execution_log: 执行日志列表
            - cluster_id: 集群ID
            - cluster_name: 集群名称
            - execution_time: 总执行时间（秒）
        """
        start_time = datetime.now()
        execution_order = self.cluster.get_execution_order()
        
        logger.info(f"[Orchestrator] 开始执行集群: {self.cluster.cluster_name} (ID: {self.cluster.cluster_id})")
        logger.info(f"[Orchestrator] 执行顺序: {[ref.alias for ref in execution_order]}")
        
        # 初始化上下文
        current_context = {
            "task_input": task_input,
            "cluster_id": self.cluster.cluster_id,
            "cluster_name": self.cluster.cluster_name,
            "execution_start_time": start_time.isoformat(),
        }
        
        if context:
            current_context.update(context)
        
        # 按顺序执行每个智能体
        previous_output = None
        
        for agent_ref in execution_order:
            agent = self.cluster.agent_definitions.get(agent_ref.agent_id)
            if not agent:
                error_msg = f"智能体 {agent_ref.agent_id} 未在集群定义中找到"
                logger.error(f"[Orchestrator] {error_msg}")
                raise ValueError(error_msg)
            
            agent_instance = self.agent_instances.get(agent_ref.agent_id)
            if not agent_instance:
                error_msg = f"智能体实例 {agent_ref.agent_id} 未找到"
                logger.error(f"[Orchestrator] {error_msg}")
                raise ValueError(error_msg)
            
            # 构建当前智能体的任务上下文
            task_context = {
                **current_context,
                "agent_alias": agent_ref.alias,
                "agent_id": agent_ref.agent_id,
                "agent_name": agent.agent_name,
                "agent_type": agent.agent_type,
                "agent_config": agent.config,
                "order": agent_ref.order,
            }
            
            # 如果有上一个智能体的输出，添加到上下文
            if previous_output is not None:
                task_context["previous_output"] = previous_output
                task_context["previous_agent"] = {
                    "alias": execution_order[agent_ref.order - 1].alias,
                    "agent_id": execution_order[agent_ref.order - 1].agent_id,
                }
            
            # 执行智能体
            step_start_time = datetime.now()
            logger.info(f"[Orchestrator] 执行智能体 [{agent_ref.alias}] {agent.agent_name} (ID: {agent_ref.agent_id})")
            
            try:
                # 更新智能体状态
                agent_instance._set_status(AgentStatus.RUNNING)
                
                # 执行智能体
                output = await agent_instance.execute(task_context)
                
                # 执行质检
                qc_result = await agent_instance.self_quality_check(output)
                
                # 更新智能体状态
                agent_instance._set_status(AgentStatus.IDLE)
                
                step_end_time = datetime.now()
                step_duration = (step_end_time - step_start_time).total_seconds()
                
                # 记录执行日志
                step_log = {
                    "step": agent_ref.order,
                    "alias": agent_ref.alias,
                    "agent_id": agent_ref.agent_id,
                    "agent_name": agent.agent_name,
                    "agent_type": agent.agent_type,
                    "start_time": step_start_time.isoformat(),
                    "end_time": step_end_time.isoformat(),
                    "duration_seconds": step_duration,
                    "output": output,
                    "qc_result": qc_result,
                    "status": "success",
                }
                
                self.execution_log.append(step_log)
                
                logger.info(
                    f"[Orchestrator] 智能体 [{agent_ref.alias}] 执行完成 "
                    f"(耗时: {step_duration:.2f}秒, QC: {'通过' if qc_result.get('passed') else '未通过'})"
                )
                
                # 将输出添加到上下文，供下一个智能体使用
                current_context[f"{agent_ref.alias}_output"] = output
                current_context[f"{agent_ref.alias}_qc"] = qc_result
                previous_output = output
                
            except Exception as e:
                step_end_time = datetime.now()
                step_duration = (step_end_time - step_start_time).total_seconds()
                
                # 更新智能体状态
                agent_instance._set_status(AgentStatus.ERROR)
                
                # 记录错误日志
                step_log = {
                    "step": agent_ref.order,
                    "alias": agent_ref.alias,
                    "agent_id": agent_ref.agent_id,
                    "agent_name": agent.agent_name,
                    "agent_type": agent.agent_type,
                    "start_time": step_start_time.isoformat(),
                    "end_time": step_end_time.isoformat(),
                    "duration_seconds": step_duration,
                    "status": "error",
                    "error": str(e),
                    "error_type": type(e).__name__,
                }
                
                self.execution_log.append(step_log)
                
                logger.error(f"[Orchestrator] 智能体 [{agent_ref.alias}] 执行失败: {e}")
                
                # 抛出异常，中断执行
                raise RuntimeError(f"智能体 [{agent_ref.alias}] {agent.agent_name} 执行失败: {e}") from e
        
        end_time = datetime.now()
        total_duration = (end_time - start_time).total_seconds()
        
        logger.info(f"[Orchestrator] 集群执行完成 (总耗时: {total_duration:.2f}秒)")
        
        # 返回最终结果
        return {
            "result": previous_output,
            "execution_log": self.execution_log,
            "cluster_id": self.cluster.cluster_id,
            "cluster_name": self.cluster.cluster_name,
            "execution_time": total_duration,
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "status": "success",
            "steps_count": len(execution_order),
        }
    
    def get_execution_log(self) -> List[Dict[str, Any]]:
        """
        获取执行日志
        
        Returns:
            执行日志列表
        """
        return self.execution_log
