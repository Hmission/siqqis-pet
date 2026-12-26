"""
Mock data for character visualization - 多样化的角色形象数据
"""

import random
from typing import Dict, Any, List


# 角色风格库
CHARACTER_STYLES = {
    "realistic": {
        "colors": ["#8B4513", "#2F4F4F", "#696969", "#000000", "#FFFFFF"],
        "description": "写实风格"
    },
    "anime": {
        "colors": ["#FF69B4", "#00CED1", "#FFD700", "#FF6347", "#9370DB"],
        "description": "动漫风格"
    },
    "cartoon": {
        "colors": ["#FF6B6B", "#4ECDC4", "#FFE66D", "#95E1D3", "#F38181"],
        "description": "卡通风格"
    }
}

# 角色类型库
CHARACTER_TYPES = {
    "detective": {
        "outfit": "风衣",
        "accessories": ["帽子", "烟斗"],
        "mood": "严肃、专注"
    },
    "servant": {
        "outfit": "制服",
        "accessories": ["围裙"],
        "mood": "友好、专业"
    },
    "villain": {
        "outfit": "黑色服装",
        "accessories": ["面具"],
        "mood": "神秘、危险"
    },
    "assistant": {
        "outfit": "休闲装",
        "accessories": ["眼镜", "笔记本"],
        "mood": "认真、可靠"
    }
}


def generate_character_mock_data(char_name: str, context: Dict[str, Any] = None) -> Dict[str, Any]:
    """
    生成多样化的角色Mock数据
    
    Args:
        char_name: 角色名称
        context: 上下文信息（如剧本内容）
        
    Returns:
        角色Mock数据字典
    """
    # 根据角色名称推断类型
    char_type = "detective"
    if "服务" in char_name or "服务员" in char_name:
        char_type = "servant"
    elif "黑手" in char_name or "幕后" in char_name or "神秘" in char_name:
        char_type = "villain"
    elif "助手" in char_name or "助手" in char_name:
        char_type = "assistant"
    
    # 随机选择风格
    style_key = random.choice(list(CHARACTER_STYLES.keys()))
    style = CHARACTER_STYLES[style_key]
    
    # 获取角色类型信息
    type_info = CHARACTER_TYPES.get(char_type, CHARACTER_TYPES["detective"])
    
    # 生成颜色
    primary_color = random.choice(style["colors"])
    secondary_color = random.choice([c for c in style["colors"] if c != primary_color])
    
    return {
        "character_name": char_name,
        "style": style_key,
        "style_description": style["description"],
        "character_type": char_type,
        "outfit": type_info["outfit"],
        "accessories": type_info["accessories"],
        "primary_color": primary_color,
        "secondary_color": secondary_color,
        "mood": type_info["mood"],
        "width": 512,
        "height": 512,
        "format": "png"
    }


def create_character_image_description(char_data: Dict[str, Any]) -> str:
    """根据角色数据生成图片描述"""
    return (
        f"{char_data['character_name']} - {char_data['style_description']}风格, "
        f"穿着{char_data['outfit']}, 配饰: {', '.join(char_data['accessories'])}, "
        f"情绪: {char_data['mood']}"
    )
