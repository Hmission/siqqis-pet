"""
Mock data for audio synthesis - 根据内容生成合理的音频Mock数据
"""

import random
from typing import Dict, Any, List


# 情绪到音频参数的映射
EMOTION_AUDIO_MAP = {
    "紧张": {"tempo": 120, "pitch": 0.8, "volume": 0.7},
    "轻松": {"tempo": 90, "pitch": 1.0, "volume": 0.5},
    "悲伤": {"tempo": 60, "pitch": 0.7, "volume": 0.4},
    "兴奋": {"tempo": 140, "pitch": 1.2, "volume": 0.8},
    "神秘": {"tempo": 80, "pitch": 0.6, "volume": 0.3},
    "严肃": {"tempo": 100, "pitch": 0.9, "volume": 0.6}
}

# BGM类型库
BGM_TYPES = {
    "suspense": {"description": "悬疑紧张", "tempo": 100},
    "dramatic": {"description": "戏剧性", "tempo": 110},
    "calm": {"description": "平静", "tempo": 80},
    "action": {"description": "动作", "tempo": 130}
}


def detect_emotion_from_text(text: str) -> str:
    """从文本中检测情绪"""
    text_lower = text.lower()
    
    if any(word in text_lower for word in ["紧张", "害怕", "恐惧", "suspense"]):
        return "紧张"
    elif any(word in text_lower for word in ["轻松", "愉快", "happy"]):
        return "轻松"
    elif any(word in text_lower for word in ["悲伤", "难过", "sad"]):
        return "悲伤"
    elif any(word in text_lower for word in ["兴奋", "激动", "excited"]):
        return "兴奋"
    elif any(word in text_lower for word in ["神秘", "mystery", "mysterious"]):
        return "神秘"
    else:
        return "严肃"


def generate_audio_mock_data(audio_type: str, text_list: List[str], context: Dict[str, Any] = None) -> Dict[str, Any]:
    """
    生成音频Mock数据
    
    Args:
        audio_type: 音频类型（narration, dialogue, bgm, sound_effects）
        text_list: 文本列表
        context: 上下文信息
        
    Returns:
        音频Mock数据字典
    """
    # 计算时长
    total_words = sum(len(text.split()) for text in text_list)
    duration = max(5.0, total_words / 3.0)
    
    if audio_type == "bgm":
        # BGM根据场景类型选择
        bgm_type = random.choice(list(BGM_TYPES.keys()))
        bgm_info = BGM_TYPES[bgm_type]
        return {
            "audio_type": audio_type,
            "bgm_type": bgm_type,
            "description": bgm_info["description"],
            "tempo": bgm_info["tempo"],
            "duration": duration * 1.2,  # BGM稍长
            "volume": 0.3,  # 背景音乐音量较低
            "format": "wav",
            "sample_rate": 44100
        }
    elif audio_type in ["narration", "dialogue"]:
        # 从文本检测情绪
        combined_text = " ".join(text_list)
        emotion = detect_emotion_from_text(combined_text)
        audio_params = EMOTION_AUDIO_MAP.get(emotion, EMOTION_AUDIO_MAP["严肃"])
        
        return {
            "audio_type": audio_type,
            "emotion": emotion,
            "tempo": audio_params["tempo"],
            "pitch": audio_params["pitch"],
            "volume": audio_params["volume"],
            "duration": duration,
            "word_count": total_words,
            "format": "wav",
            "sample_rate": 44100
        }
    else:  # sound_effects
        return {
            "audio_type": audio_type,
            "duration": random.uniform(0.5, 3.0),
            "volume": random.uniform(0.4, 0.8),
            "format": "wav",
            "sample_rate": 44100
        }
