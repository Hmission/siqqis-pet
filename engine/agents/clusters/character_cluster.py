"""
Character Cluster - 角色设计智能体集群
Workflow: Storyboard → Character Prompt → QC → Character Design → QC
"""

from typing import Dict, Any
from agents.clusters.base_cluster import BaseAgentCluster
import time
import random


class CharacterCluster(BaseAgentCluster):
    """
    角色设计智能体集群
    
    内部智能体:
    - character_prompt_agent: 角色提示词智能体
    - character_prompt_qc_agent: 角色提示词质检智能体
    - character_design_agent: 角色设计智能体
    - character_design_qc_agent: 角色设计质检智能体
    
    输入: 分镜脚本（包含角色信息）
    输出: 角色视觉设计（图像资源路径、设计参数）
    """
    
    def __init__(self):
        super().__init__(cluster_name="角色设计智能体集群")
        
    async def draft_generate(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        A阶段：初稿生成 - 根据分镜提取角色并生成初步设计
        """
        storyboard = input_data.get("storyboard", {})
        scenes = storyboard.get("scenes", [])
        
        if not scenes:
            raise ValueError("缺少分镜脚本输入")
        
        await self._simulate_processing(800, 2000)
        
        # 提取所有角色
        all_characters = set()
        for scene in scenes:
            chars = scene.get("characters", [])
            if isinstance(chars, list):
                all_characters.update(chars)
            elif isinstance(chars, str) and chars:
                all_characters.add(chars)
        
        if not all_characters:
            all_characters = {"主角"}  # 默认角色
        
        # 生成角色设计
        character_designs = {}
        for char_name in all_characters:
            character_designs[char_name] = {
                "name": char_name,
                "design_params": {
                    "style": "realistic",
                    "age_range": "20-30",
                    "gender": "unknown",
                    "clothing_style": "casual",
                    "color_palette": ["#4A90A4", "#2D5A27", "#8B4513"],
                },
                "visual_description": f"{char_name}的视觉设计草稿",
                "reference_image": None,  # 初稿阶段无图片
                "status": "draft",
            }
        
        return {
            "draft_characters": character_designs,
            "character_count": len(character_designs),
            "source_scenes": len(scenes),
            "metadata": {
                "generator": "character_design_agent",
                "version": "1.0",
                "stage": "draft",
                "timestamp": time.time(),
            }
        }
    
    async def draft_qc(self, draft_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        AA阶段：初稿质检 - 检查角色设计的完整性
        """
        await self._simulate_processing(400, 1000)
        
        characters = draft_output.get("draft_characters", {})
        
        issues = []
        score = 1.0
        
        if not characters:
            issues.append("未检测到任何角色设计")
            score = 0.0
        else:
            required_params = ["style", "age_range", "clothing_style"]
            
            for char_name, design in characters.items():
                params = design.get("design_params", {})
                missing = [p for p in required_params if p not in params]
                
                if missing:
                    issues.append(f"角色'{char_name}'缺少设计参数: {', '.join(missing)}")
                    score -= 0.15
                
                if not design.get("visual_description"):
                    issues.append(f"角色'{char_name}'缺少视觉描述")
                    score -= 0.1
        
        score = max(0.0, min(1.0, score))
        passed = score >= 0.7
        
        return {
            "score": round(score, 3),
            "passed": passed,
            "issues": issues,
            "details": {
                "total_characters": len(characters),
                "characters_checked": list(characters.keys()),
            },
            "recommendations": [
                "确保每个角色都有完整的设计参数",
                "添加详细的视觉描述以便后续生成",
            ] if not passed else []
        }
    
    async def production_generate(self, draft_output: Dict[str, Any], qc_feedback: Dict[str, Any]) -> Dict[str, Any]:
        """
        B阶段：生产稿生成 - 生成完整的角色视觉资源
        """
        await self._simulate_processing(1000, 3000)
        
        draft_characters = draft_output.get("draft_characters", {})
        
        # 生成生产级角色设计
        production_characters = {}
        for char_name, draft_design in draft_characters.items():
            prod_design = draft_design.copy()
            prod_design["design_params"] = draft_design.get("design_params", {}).copy()
            
            # 补充缺失的参数
            params = prod_design["design_params"]
            if "style" not in params:
                params["style"] = "realistic"
            if "age_range" not in params:
                params["age_range"] = "20-30"
            if "clothing_style" not in params:
                params["clothing_style"] = "casual"
            
            # 添加生产级信息
            prod_design["reference_image"] = f"/assets/characters/{char_name.replace(' ', '_')}_v1.png"
            prod_design["poses"] = ["standing", "walking", "sitting"]
            prod_design["expressions"] = ["neutral", "happy", "sad", "angry"]
            prod_design["status"] = "production"
            prod_design["resolution"] = "1024x1024"
            prod_design["format"] = "PNG"
            
            production_characters[char_name] = prod_design
        
        return {
            "production_characters": production_characters,
            "character_count": len(production_characters),
            "total_assets": len(production_characters) * 4,  # 每个角色4个表情
            "metadata": {
                "generator": "character_design_agent",
                "version": "1.0",
                "stage": "production",
                "timestamp": time.time(),
            }
        }
    
    async def production_qc(self, production_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        BB阶段：生产稿质检 - 最终质量检查
        """
        await self._simulate_processing(500, 1200)
        
        characters = production_output.get("production_characters", {})
        
        issues = []
        score = 1.0
        
        required_fields = ["reference_image", "poses", "expressions", "resolution"]
        
        for char_name, design in characters.items():
            missing = [f for f in required_fields if f not in design]
            if missing:
                issues.append(f"角色'{char_name}'缺少生产级字段: {', '.join(missing)}")
                score -= 0.2
            
            # 检查资源完整性
            if design.get("status") != "production":
                issues.append(f"角色'{char_name}'状态不是production")
                score -= 0.1
        
        # 风格一致性检查（模拟）
        if len(characters) > 1:
            consistency_score = 0.85 + random.uniform(0, 0.15)
            if consistency_score < 0.8:
                issues.append("角色之间风格一致性不足")
                score -= 0.15
        
        score = max(0.0, min(1.0, score))
        passed = score >= 0.8
        
        return {
            "score": round(score, 3),
            "passed": passed,
            "issues": issues,
            "details": {
                "total_characters": len(characters),
                "production_ready": passed,
                "total_assets": production_output.get("total_assets", 0),
            },
            "recommendations": [] if passed else ["请检查上述问题并修正"]
        }
    
    async def _simulate_processing(self, min_ms: int, max_ms: int):
        """模拟处理延迟"""
        import asyncio
        delay = random.uniform(min_ms, max_ms) / 1000
        await asyncio.sleep(delay)
