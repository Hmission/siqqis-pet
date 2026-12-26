"""FanOut/Gather 契约类型 — 管道免疫系统"""
from typing import TypedDict, List, Dict, Any, Literal


class TaskBatchInput(TypedDict):
    """扇出输入：任务批次数据"""
    tasks: List[Dict[str, Any]]
    split_by: str
    source_node_id: str


class FanOutResult(TypedDict):
    """扇出结果：Gather 阶段输出的标准结构"""
    __is_task_batch_result__: Literal[True]
    task_results: List[Dict[str, Any]]
    success_count: int
    total_count: int
    task_batch: Dict[str, Any]


class GatherResult(TypedDict):
    """Gather 解包后的标准结构，各通道为数组"""
    text: List[str]
    json: List[Dict[str, Any]]
    image: List[str]
    audio: List[str]
    video: List[str]
    task_batch: List[Any]
