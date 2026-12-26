"""
Mock data for scene image generation - 根据场景描述生成合理的Mock数据
"""

import random
from typing import Dict, Any
import re


# 场景类型库
SCENE_TYPES = {
    "indoor": {
        "lighting": ["warm", "soft", "artificial"],
        "colors": ["#F5F5DC", "#FFF8DC", "#F0E68C", "#D3D3D3"],
        "mood": "室内、私密"
    },
    "outdoor": {
        "lighting": ["bright", "natural", "sunny"],
        "colors": ["#87CEEB", "#98FB98", "#F0E68C", "#FFE4B5"],
        "mood": "户外、开阔"
    },
    "night": {
        "lighting": ["dark", "moonlight", "artificial"],
        "colors": ["#191970", "#000080", "#2F4F4F", "#696969"],
        "mood": "夜晚、神秘"
    },
    "factory": {
        "lighting": ["dim", "industrial", "harsh"],
        "colors": ["#696969", "#808080", "#A9A9A9", "#C0C0C0"],
        "mood": "工业、废弃"
    }
}

# 镜头类型库
SHOT_TYPES = {
    "wide": {"fov": "wide", "focus": "environment"},
    "medium": {"fov": "medium", "focus": "characters"},
    "close_up": {"fov": "narrow", "focus": "face"}
}


def detect_scene_type(description: str) -> str:
    """根据描述检测场景类型"""
    description_lower = description.lower()
    
    if any(word in description_lower for word in ["夜晚", "夜", "night", "dark"]):
        return "night"
    elif any(word in description_lower for word in ["工厂", "factory", "废弃"]):
        return "factory"
    elif any(word in description_lower for word in ["户外", "外", "outdoor", "街", "街道"]):
        return "outdoor"
    else:
        return "indoor"


def generate_scene_mock_data(scene: Dict[str, Any]) -> Dict[str, Any]:
    """
    根据场景信息生成合理的Mock数据
    
    Args:
        scene: 场景数据（包含description等）
        
    Returns:
        场景Mock数据字典
    """
    description = scene.get("description", "")
    shot_type = scene.get("shot_type", "medium")
    
    # 检测场景类型
    scene_type_key = detect_scene_type(description)
    scene_type = SCENE_TYPES[scene_type_key]
    
    # 选择颜色和光照
    bg_color = random.choice(scene_type["colors"])
    lighting = random.choice(scene_type["lighting"])
    
    # 根据镜头类型调整
    shot_info = SHOT_TYPES.get(shot_type, SHOT_TYPES["medium"])
    
    # 提取时间信息
    time_info = "day"
    if "夜" in description or "night" in description.lower():
        time_info = "night"
    elif "早晨" in description or "morning" in description.lower():
        time_info = "morning"
    elif "下午" in description or "afternoon" in description.lower():
        time_info = "afternoon"
    
    return {
        "scene_id": scene.get("scene_id", 0),
        "scene_type": scene_type_key,
        "description": description,
        "shot_type": shot_type,
        "background_color": bg_color,
        "lighting": lighting,
        "time_of_day": time_info,
        "mood": scene_type["mood"],
        "fov": shot_info["fov"],
        "focus": shot_info["focus"],
        "width": 1920,
        "height": 1080,
        "format": "png"
    }


def create_scene_image_description(scene_data: Dict[str, Any]) -> str:
    """根据场景数据生成图片描述"""
    return (
        f"场景{scene_data['scene_id']}: {scene_data['description']}, "
        f"{scene_data['scene_type']}类型, {scene_data['time_of_day']}时段, "
        f"{scene_data['shot_type']}镜头, 光照: {scene_data['lighting']}"
    )
