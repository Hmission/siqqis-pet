"""
[已废弃] Agent Clusters module.

按纯壳子架构（canvas-container-architecture.mdc P2/P3），
集群和智能体不区分业务类型。旧的8个业务集群类（StoryboardCluster 等）
仅供旧 pipeline 引擎向后兼容使用，新画布工作流引擎不再引用。

新架构下集群执行由 services/api_node_executor_core.py 统一处理。
"""

# 旧 pipeline 引擎仍可能 import 这些类，保留导出避免运行时报错
from agents.clusters.base_cluster import BaseAgentCluster, ClusterStepLog, ClusterResult
from agents.clusters.storyboard_cluster import StoryboardCluster
from agents.clusters.character_cluster import CharacterCluster
from agents.clusters.scene_image_cluster import SceneImageCluster
from agents.clusters.video_segment_cluster import VideoSegmentCluster
from agents.clusters.audio_cluster import AudioCluster
from agents.clusters.compositing_cluster import CompositingCluster

__all__ = [
    "BaseAgentCluster",
    "ClusterStepLog",
    "ClusterResult",
    "StoryboardCluster",
    "CharacterCluster",
    "SceneImageCluster",
    "VideoSegmentCluster",
    "AudioCluster",
    "CompositingCluster",
]
