"""
Storyboard Cluster - 分镜脚本智能体集群
Workflow: Script → Storyboard Generation → QC
"""

from typing import Dict, Any
from agents.clusters.base_cluster import BaseAgentCluster
import time
import random


class StoryboardCluster(BaseAgentCluster):
    """
    分镜脚本智能体集群
    
    内部智能体:
    - storyboard_script_agent: 分镜脚本生成智能体
    - storyboard_script_qc_agent: 分镜脚本质检智能体
    
    输入: 原始剧本文本
    输出: 结构化分镜脚本（包含场景、镜头、时长等）
    """
    
    def __init__(self):
        super().__init__(cluster_name="分镜脚本智能体集群")
        
    async def draft_generate(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        A阶段：初稿生成 - 将剧本转换为初步分镜脚本
        """
        script = input_data.get("script", "")
        
        if not script:
            raise ValueError("缺少剧本输入")
        
        # 模拟处理时间
        await self._simulate_processing(500, 1500)
        
        # 解析剧本，生成初步分镜
        scenes = self._parse_script_to_scenes(script)
        
        return {
            "draft_storyboard": {
                "title": input_data.get("title", "未命名项目"),
                "scenes": scenes,
                "total_scenes": len(scenes),
                "estimated_duration": sum(s.get("duration_seconds", 3) for s in scenes),
                "stage": "draft",
            },
            "raw_script": script,
            "metadata": {
                "generator": "storyboard_agent",
                "version": "1.0",
                "timestamp": time.time(),
            }
        }
    
    async def draft_qc(self, draft_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        AA阶段：初稿质检 - 检查分镜脚本的完整性和规范性
        """
        await self._simulate_processing(300, 800)
        
        storyboard = draft_output.get("draft_storyboard", {})
        scenes = storyboard.get("scenes", [])
        
        issues = []
        score = 1.0
        
        # 检查场景数量
        if len(scenes) < 3:
            issues.append("场景数量过少，建议至少3个场景")
            score -= 0.2
        
        # 检查每个场景的完整性
        required_fields = ["scene_id", "description", "shot_type", "duration_seconds"]
        for i, scene in enumerate(scenes):
            missing_fields = [f for f in required_fields if f not in scene]
            if missing_fields:
                issues.append(f"场景{i+1}缺少字段: {', '.join(missing_fields)}")
                score -= 0.1
            
            # 检查时长合理性
            duration = scene.get("duration_seconds", 0)
            if duration < 1 or duration > 30:
                issues.append(f"场景{i+1}时长不合理: {duration}秒")
                score -= 0.05
        
        # 检查总时长
        total_duration = storyboard.get("estimated_duration", 0)
        if total_duration < 10:
            issues.append(f"总时长过短: {total_duration}秒")
            score -= 0.1
        
        score = max(0.0, min(1.0, score))
        passed = score >= 0.7
        
        return {
            "score": round(score, 3),
            "passed": passed,
            "issues": issues,
            "details": {
                "total_scenes": len(scenes),
                "total_duration": total_duration,
                "checked_items": len(required_fields) * len(scenes) + 2,
            },
            "recommendations": [
                "确保每个场景都有完整的描述",
                "镜头时长建议在2-10秒之间",
            ] if not passed else []
        }
    
    async def production_generate(self, draft_output: Dict[str, Any], qc_feedback: Dict[str, Any]) -> Dict[str, Any]:
        """
        B阶段：生产稿生成 - 根据质检反馈优化分镜脚本
        """
        await self._simulate_processing(600, 1800)
        
        draft_storyboard = draft_output.get("draft_storyboard", {})
        scenes = draft_storyboard.get("scenes", []).copy()
        
        # 根据质检反馈优化
        issues = qc_feedback.get("issues", [])
        
        # 优化场景
        optimized_scenes = []
        for i, scene in enumerate(scenes):
            optimized_scene = scene.copy()
            
            # 确保所有必需字段存在
            if "scene_id" not in optimized_scene:
                optimized_scene["scene_id"] = i + 1
            if "shot_type" not in optimized_scene:
                optimized_scene["shot_type"] = "medium"
            if "duration_seconds" not in optimized_scene:
                optimized_scene["duration_seconds"] = 3
            
            # 调整不合理的时长
            if optimized_scene["duration_seconds"] < 1:
                optimized_scene["duration_seconds"] = 2
            elif optimized_scene["duration_seconds"] > 30:
                optimized_scene["duration_seconds"] = 10
            
            # 添加生产级别的额外字段
            optimized_scene["camera_movement"] = optimized_scene.get("camera_movement", "static")
            optimized_scene["transition"] = optimized_scene.get("transition", "cut")
            optimized_scene["audio_cue"] = optimized_scene.get("audio_cue", "")
            
            optimized_scenes.append(optimized_scene)
        
        return {
            "production_storyboard": {
                "title": draft_storyboard.get("title", "未命名项目"),
                "scenes": optimized_scenes,
                "total_scenes": len(optimized_scenes),
                "estimated_duration": sum(s.get("duration_seconds", 3) for s in optimized_scenes),
                "stage": "production",
                "optimizations_applied": len(issues),
            },
            "metadata": {
                "generator": "storyboard_agent",
                "version": "1.0",
                "stage": "production",
                "timestamp": time.time(),
            }
        }
    
    async def production_qc(self, production_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        BB阶段：生产稿质检 - 最终质量检查
        """
        await self._simulate_processing(400, 1000)
        
        storyboard = production_output.get("production_storyboard", {})
        scenes = storyboard.get("scenes", [])
        
        issues = []
        score = 1.0
        
        # 严格检查
        required_fields = ["scene_id", "description", "shot_type", "duration_seconds", 
                          "camera_movement", "transition"]
        
        for i, scene in enumerate(scenes):
            missing_fields = [f for f in required_fields if f not in scene]
            if missing_fields:
                issues.append(f"场景{i+1}缺少生产级字段: {', '.join(missing_fields)}")
                score -= 0.15
            
            # 检查描述长度
            desc = scene.get("description", "")
            if len(desc) < 10:
                issues.append(f"场景{i+1}描述过短")
                score -= 0.05
        
        # 检查整体连贯性（模拟）
        if len(scenes) >= 2:
            coherence_score = 0.9 + random.uniform(0, 0.1)
            if coherence_score < 0.85:
                issues.append("场景之间连贯性不足")
                score -= 0.1
        
        score = max(0.0, min(1.0, score))
        passed = score >= 0.8  # 生产稿要求更高
        
        return {
            "score": round(score, 3),
            "passed": passed,
            "issues": issues,
            "details": {
                "total_scenes": len(scenes),
                "total_duration": storyboard.get("estimated_duration", 0),
                "production_ready": passed,
            },
            "recommendations": [] if passed else ["请检查上述问题并修正"]
        }
    
    def _parse_script_to_scenes(self, script: str) -> list:
        """将剧本文本解析为场景列表"""
        # 简单的分段解析
        paragraphs = [p.strip() for p in script.split('\n\n') if p.strip()]
        
        if not paragraphs:
            paragraphs = [p.strip() for p in script.split('\n') if p.strip()]
        
        if not paragraphs:
            paragraphs = [script]
        
        scenes = []
        shot_types = ["wide", "medium", "close_up", "extreme_close_up"]
        
        for i, para in enumerate(paragraphs[:10]):  # 最多10个场景
            scene = {
                "scene_id": i + 1,
                "description": para[:200] if len(para) > 200 else para,
                "shot_type": shot_types[i % len(shot_types)],
                "duration_seconds": max(2, min(10, len(para) // 20 + 2)),
                "characters": self._extract_characters(para),
                "dialogue": self._extract_dialogue(para),
            }
            scenes.append(scene)
        
        return scenes
    
    def _extract_characters(self, text: str) -> list:
        """从文本中提取角色（简单实现）"""
        # 查找引号前的名字或常见角色词
        characters = []
        common_chars = ["主角", "配角", "旁白", "男主", "女主", "小明", "小红"]
        for char in common_chars:
            if char in text:
                characters.append(char)
        return characters[:3]  # 最多3个角色
    
    def _extract_dialogue(self, text: str) -> str:
        """从文本中提取对话（简单实现）"""
        # 查找引号内容
        import re
        matches = re.findall(r'["""](.*?)["""]', text)
        if matches:
            return matches[0][:100]
        return ""
    
    async def _simulate_processing(self, min_ms: int, max_ms: int):
        """模拟处理延迟"""
        import asyncio
        delay = random.uniform(min_ms, max_ms) / 1000
        await asyncio.sleep(delay)
