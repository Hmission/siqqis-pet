"""
Scene Image Cluster - 分镜画面智能体集群
Workflow: Storyboard + Characters → Scene Image Prompt → QC → Scene Image Gen → QC
"""

from typing import Dict, Any
from agents.clusters.base_cluster import BaseAgentCluster
import time
import random


class SceneImageCluster(BaseAgentCluster):
    """
    分镜画面智能体集群
    
    内部智能体:
    - scene_image_prompt_agent: 分镜画面提示词智能体
    - scene_image_prompt_qc_agent: 分镜画面提示词质检智能体
    - scene_image_gen_agent: 分镜画面生成智能体
    - scene_image_qc_agent: 分镜画面质检智能体
    
    输入: 分镜脚本 + 角色设计
    输出: 每个场景的画面图像
    """
    
    def __init__(self):
        super().__init__(cluster_name="分镜画面智能体集群")
        
    async def draft_generate(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        A阶段：初稿生成 - 根据分镜和角色生成初步场景画面
        """
        storyboard = input_data.get("storyboard", {})
        characters = input_data.get("characters", {})
        scenes = storyboard.get("scenes", [])
        
        if not scenes:
            raise ValueError("缺少分镜脚本输入")
        
        await self._simulate_processing(1000, 3000)
        
        # 生成每个场景的画面
        scene_images = []
        for scene in scenes:
            scene_id = scene.get("scene_id", len(scene_images) + 1)
            description = scene.get("description", "")
            shot_type = scene.get("shot_type", "medium")
            
            scene_image = {
                "scene_id": scene_id,
                "description": description,
                "shot_type": shot_type,
                "image_prompt": self._generate_image_prompt(scene, characters),
                "draft_image": None,  # 初稿阶段概念描述
                "composition": {
                    "aspect_ratio": "16:9",
                    "resolution": "1280x720",  # 初稿低分辨率
                    "style": "sketch",
                },
                "characters_in_scene": scene.get("characters", []),
                "status": "draft",
            }
            scene_images.append(scene_image)
        
        return {
            "draft_scene_images": scene_images,
            "scene_count": len(scene_images),
            "metadata": {
                "generator": "scene_image_agent",
                "version": "1.0",
                "stage": "draft",
                "timestamp": time.time(),
            }
        }
    
    async def draft_qc(self, draft_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        AA阶段：初稿质检 - 检查场景画面的完整性和构图
        """
        await self._simulate_processing(500, 1200)
        
        scene_images = draft_output.get("draft_scene_images", [])
        
        issues = []
        score = 1.0
        
        if not scene_images:
            issues.append("未检测到任何场景画面")
            score = 0.0
        else:
            for scene_img in scene_images:
                scene_id = scene_img.get("scene_id")
                
                # 检查必要字段
                if not scene_img.get("image_prompt"):
                    issues.append(f"场景{scene_id}缺少图像提示词")
                    score -= 0.15
                
                if not scene_img.get("composition"):
                    issues.append(f"场景{scene_id}缺少构图信息")
                    score -= 0.1
                
                # 检查提示词长度
                prompt = scene_img.get("image_prompt", "")
                if len(prompt) < 20:
                    issues.append(f"场景{scene_id}提示词过短")
                    score -= 0.05
        
        score = max(0.0, min(1.0, score))
        passed = score >= 0.7
        
        return {
            "score": round(score, 3),
            "passed": passed,
            "issues": issues,
            "details": {
                "total_scenes": len(scene_images),
                "scenes_with_prompts": sum(1 for s in scene_images if s.get("image_prompt")),
            },
            "recommendations": [
                "确保每个场景都有详细的图像提示词",
                "添加完整的构图和风格信息",
            ] if not passed else []
        }
    
    async def production_generate(self, draft_output: Dict[str, Any], qc_feedback: Dict[str, Any]) -> Dict[str, Any]:
        """
        B阶段：生产稿生成 - 生成高质量场景画面
        """
        await self._simulate_processing(2000, 5000)
        
        draft_images = draft_output.get("draft_scene_images", [])
        
        # 生成生产级场景画面
        production_images = []
        for draft_img in draft_images:
            prod_img = draft_img.copy()
            
            # 升级分辨率和质量
            prod_img["composition"] = {
                "aspect_ratio": "16:9",
                "resolution": "1920x1080",  # 生产级高分辨率
                "style": "cinematic",
            }
            
            # 添加生产级信息
            scene_id = prod_img.get("scene_id", 0)
            prod_img["production_image"] = f"/assets/scenes/scene_{scene_id}_v1.png"
            prod_img["render_settings"] = {
                "quality": "high",
                "color_depth": "16bit",
                "format": "PNG",
            }
            prod_img["lighting"] = self._determine_lighting(prod_img.get("description", ""))
            prod_img["status"] = "production"
            
            production_images.append(prod_img)
        
        return {
            "production_scene_images": production_images,
            "scene_count": len(production_images),
            "total_resolution": "1920x1080",
            "metadata": {
                "generator": "scene_image_agent",
                "version": "1.0",
                "stage": "production",
                "timestamp": time.time(),
            }
        }
    
    async def production_qc(self, production_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        BB阶段：生产稿质检 - 最终质量检查
        """
        await self._simulate_processing(600, 1500)
        
        scene_images = production_output.get("production_scene_images", [])
        
        issues = []
        score = 1.0
        
        required_fields = ["production_image", "render_settings", "lighting"]
        
        for scene_img in scene_images:
            scene_id = scene_img.get("scene_id")
            
            missing = [f for f in required_fields if f not in scene_img]
            if missing:
                issues.append(f"场景{scene_id}缺少生产级字段: {', '.join(missing)}")
                score -= 0.15
            
            # 检查分辨率
            comp = scene_img.get("composition", {})
            if comp.get("resolution") != "1920x1080":
                issues.append(f"场景{scene_id}分辨率不符合要求")
                score -= 0.1
            
            # 风格一致性（模拟）
            if scene_img.get("status") != "production":
                issues.append(f"场景{scene_id}状态不是production")
                score -= 0.05
        
        # 整体视觉一致性检查
        if len(scene_images) > 1:
            visual_consistency = 0.85 + random.uniform(0, 0.15)
            if visual_consistency < 0.8:
                issues.append("场景之间视觉风格一致性不足")
                score -= 0.1
        
        score = max(0.0, min(1.0, score))
        passed = score >= 0.8
        
        return {
            "score": round(score, 3),
            "passed": passed,
            "issues": issues,
            "details": {
                "total_scenes": len(scene_images),
                "production_ready": passed,
            },
            "recommendations": [] if passed else ["请检查上述问题并修正"]
        }
    
    def _generate_image_prompt(self, scene: Dict[str, Any], characters: Dict[str, Any]) -> str:
        """根据场景和角色生成图像提示词"""
        description = scene.get("description", "")
        shot_type = scene.get("shot_type", "medium")
        scene_chars = scene.get("characters", [])
        
        shot_type_desc = {
            "wide": "wide shot, establishing shot",
            "medium": "medium shot",
            "close_up": "close-up shot",
            "extreme_close_up": "extreme close-up",
        }
        
        prompt_parts = [
            f"Cinematic {shot_type_desc.get(shot_type, 'medium shot')}",
            description[:100] if description else "scene",
        ]
        
        if scene_chars:
            char_names = scene_chars if isinstance(scene_chars, list) else [scene_chars]
            prompt_parts.append(f"featuring {', '.join(char_names[:2])}")
        
        prompt_parts.extend(["high quality", "detailed", "professional lighting"])
        
        return ", ".join(prompt_parts)
    
    def _determine_lighting(self, description: str) -> Dict[str, str]:
        """根据场景描述确定光照设置"""
        lighting = {
            "type": "natural",
            "intensity": "medium",
            "color_temperature": "neutral",
        }
        
        desc_lower = description.lower()
        if any(word in desc_lower for word in ["夜", "晚", "黑暗", "night", "dark"]):
            lighting["type"] = "artificial"
            lighting["intensity"] = "low"
            lighting["color_temperature"] = "warm"
        elif any(word in desc_lower for word in ["阳光", "白天", "明亮", "sunny", "bright"]):
            lighting["type"] = "natural"
            lighting["intensity"] = "high"
            lighting["color_temperature"] = "warm"
        
        return lighting
    
    async def _simulate_processing(self, min_ms: int, max_ms: int):
        """模拟处理延迟"""
        import asyncio
        delay = random.uniform(min_ms, max_ms) / 1000
        await asyncio.sleep(delay)
