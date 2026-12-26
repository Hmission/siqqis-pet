"""
Audio Cluster - 音频生成智能体集群
Workflow: Storyboard → Voiceover/BGM Prompts → QC → Voiceover/BGM Gen → QC
"""

from typing import Dict, Any
from agents.clusters.base_cluster import BaseAgentCluster
import time
import random


class AudioCluster(BaseAgentCluster):
    """
    音频生成智能体集群
    
    内部智能体（配音相关）:
    - voiceover_prompt_agent: 配音提示词生成智能体
    - voiceover_prompt_qc_agent: 配音提示词质检智能体
    - voiceover_gen_agent: 配音生成智能体
    - voiceover_qc_agent: 配音质检智能体
    
    内部智能体（配乐相关）:
    - bgm_prompt_agent: 配乐提示词生成智能体
    - bgm_prompt_qc_agent: 配乐提示词质检智能体
    - bgm_gen_agent: 配乐生成智能体
    - bgm_qc_agent: 配乐质检智能体
    
    输入: 分镜脚本（包含对话、旁白信息）
    输出: 完整的音频轨道（配音、配乐）
    """
    
    def __init__(self):
        super().__init__(cluster_name="音频生成智能体集群")
        
    async def draft_generate(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        A阶段：初稿生成 - 根据分镜生成初步音频内容
        """
        storyboard = input_data.get("storyboard", {})
        scenes = storyboard.get("scenes", [])
        
        if not scenes:
            raise ValueError("缺少分镜脚本输入")
        
        await self._simulate_processing(1000, 2500)
        
        # 提取音频内容
        narration_texts = []
        dialogue_texts = []
        audio_cues = []
        
        for scene in scenes:
            dialogue = scene.get("dialogue", "")
            if dialogue:
                if "旁白" in dialogue or "（旁白）" in dialogue:
                    narration_texts.append(dialogue)
                else:
                    dialogue_texts.append(dialogue)
            
            audio_cue = scene.get("audio_cue", "")
            if audio_cue:
                audio_cues.append(audio_cue)
        
        # 计算总时长
        total_duration = sum(s.get("duration_seconds", 3) for s in scenes)
        
        # 生成音频轨道规划
        audio_tracks = {
            "narration": {
                "texts": narration_texts,
                "voice_style": "professional",
                "language": "zh-CN",
                "estimated_duration": len(" ".join(narration_texts)) / 5,  # 估算
                "status": "draft",
            },
            "dialogue": {
                "texts": dialogue_texts,
                "voices": ["male_1", "female_1"],  # 默认声音
                "estimated_duration": len(" ".join(dialogue_texts)) / 4,
                "status": "draft",
            },
            "bgm": {
                "style": self._determine_bgm_style(scenes),
                "mood": "neutral",
                "duration": total_duration,
                "volume": 0.3,
                "status": "draft",
            },
            "sound_effects": {
                "cues": audio_cues,
                "auto_detect": True,
                "status": "draft",
            }
        }
        
        return {
            "draft_audio_tracks": audio_tracks,
            "total_duration": total_duration,
            "track_count": len(audio_tracks),
            "metadata": {
                "generator": "audio_synthesis_agent",
                "version": "1.0",
                "stage": "draft",
                "timestamp": time.time(),
            }
        }
    
    async def draft_qc(self, draft_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        AA阶段：初稿质检 - 检查音频规划的完整性
        """
        await self._simulate_processing(400, 1000)
        
        tracks = draft_output.get("draft_audio_tracks", {})
        total_duration = draft_output.get("total_duration", 0)
        
        issues = []
        score = 1.0
        
        if not tracks:
            issues.append("未检测到任何音频轨道规划")
            score = 0.0
        else:
            # 检查旁白
            narration = tracks.get("narration", {})
            if not narration.get("texts") and not narration.get("voice_style"):
                issues.append("旁白轨道配置不完整")
                score -= 0.1
            
            # 检查BGM
            bgm = tracks.get("bgm", {})
            if not bgm.get("style"):
                issues.append("背景音乐缺少风格设置")
                score -= 0.1
            
            bgm_duration = bgm.get("duration", 0)
            if bgm_duration < total_duration * 0.8:
                issues.append("背景音乐时长可能不足以覆盖整个视频")
                score -= 0.05
            
            # 检查音量设置
            bgm_volume = bgm.get("volume", 1.0)
            if bgm_volume > 0.5:
                issues.append("背景音乐音量可能过大，会影响旁白/对话")
                score -= 0.05
        
        score = max(0.0, min(1.0, score))
        passed = score >= 0.7
        
        return {
            "score": round(score, 3),
            "passed": passed,
            "issues": issues,
            "details": {
                "track_count": len(tracks),
                "total_duration": total_duration,
                "has_narration": bool(tracks.get("narration", {}).get("texts")),
                "has_bgm": bool(tracks.get("bgm")),
            },
            "recommendations": [
                "确保背景音乐时长足够",
                "调整音量平衡，旁白/对话应清晰可听",
            ] if not passed else []
        }
    
    async def production_generate(self, draft_output: Dict[str, Any], qc_feedback: Dict[str, Any]) -> Dict[str, Any]:
        """
        B阶段：生产稿生成 - 合成实际音频文件
        """
        await self._simulate_processing(2000, 5000)
        
        draft_tracks = draft_output.get("draft_audio_tracks", {})
        total_duration = draft_output.get("total_duration", 0)
        
        # 生成生产级音频
        production_tracks = {}
        
        # 处理旁白
        narration = draft_tracks.get("narration", {}).copy()
        narration["audio_file"] = "/assets/audio/narration_v1.wav"
        narration["format"] = {"sample_rate": 44100, "channels": 1, "bit_depth": 16}
        narration["status"] = "production"
        production_tracks["narration"] = narration
        
        # 处理对话
        dialogue = draft_tracks.get("dialogue", {}).copy()
        dialogue["audio_file"] = "/assets/audio/dialogue_v1.wav"
        dialogue["format"] = {"sample_rate": 44100, "channels": 1, "bit_depth": 16}
        dialogue["status"] = "production"
        production_tracks["dialogue"] = dialogue
        
        # 处理BGM
        bgm = draft_tracks.get("bgm", {}).copy()
        bgm["audio_file"] = "/assets/audio/bgm_v1.mp3"
        bgm["format"] = {"sample_rate": 44100, "channels": 2, "bit_depth": 16}
        bgm["loop"] = bgm.get("duration", 0) > 60  # 超过60秒需要循环
        bgm["fade_in"] = 2.0
        bgm["fade_out"] = 3.0
        bgm["status"] = "production"
        production_tracks["bgm"] = bgm
        
        # 处理音效
        sfx = draft_tracks.get("sound_effects", {}).copy()
        sfx["audio_files"] = ["/assets/audio/sfx_1.wav", "/assets/audio/sfx_2.wav"]
        sfx["format"] = {"sample_rate": 44100, "channels": 1, "bit_depth": 16}
        sfx["status"] = "production"
        production_tracks["sound_effects"] = sfx
        
        return {
            "production_audio_tracks": production_tracks,
            "total_duration": total_duration,
            "track_count": len(production_tracks),
            "master_settings": {
                "sample_rate": 44100,
                "bit_depth": 16,
                "format": "WAV",
                "normalization": -3,  # dB
            },
            "metadata": {
                "generator": "audio_synthesis_agent",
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
        
        tracks = production_output.get("production_audio_tracks", {})
        
        issues = []
        score = 1.0
        
        required_track_fields = ["audio_file", "format", "status"]
        
        for track_name, track_data in tracks.items():
            missing = [f for f in required_track_fields if f not in track_data]
            if missing:
                issues.append(f"轨道'{track_name}'缺少字段: {', '.join(missing)}")
                score -= 0.15
            
            if track_data.get("status") != "production":
                issues.append(f"轨道'{track_name}'状态不是production")
                score -= 0.05
            
            # 检查格式
            fmt = track_data.get("format", {})
            if fmt.get("sample_rate", 0) < 44100:
                issues.append(f"轨道'{track_name}'采样率不足")
                score -= 0.1
        
        # 音频同步检查（模拟）
        sync_quality = 0.88 + random.uniform(0, 0.12)
        if sync_quality < 0.85:
            issues.append("音轨之间可能存在同步问题")
            score -= 0.1
        
        # 音量平衡检查（模拟）
        balance_quality = 0.85 + random.uniform(0, 0.15)
        if balance_quality < 0.8:
            issues.append("音量平衡可能需要调整")
            score -= 0.05
        
        score = max(0.0, min(1.0, score))
        passed = score >= 0.8
        
        return {
            "score": round(score, 3),
            "passed": passed,
            "issues": issues,
            "details": {
                "track_count": len(tracks),
                "total_duration": production_output.get("total_duration", 0),
                "master_settings": production_output.get("master_settings"),
                "production_ready": passed,
            },
            "recommendations": [] if passed else ["请检查上述问题并修正"]
        }
    
    def _determine_bgm_style(self, scenes: list) -> str:
        """根据场景内容确定背景音乐风格"""
        # 简单的关键词匹配
        all_text = " ".join([
            str(s.get("description", "")) + str(s.get("dialogue", ""))
            for s in scenes
        ]).lower()
        
        if any(word in all_text for word in ["紧张", "危险", "战斗", "追逐"]):
            return "tense"
        elif any(word in all_text for word in ["浪漫", "爱情", "温馨"]):
            return "romantic"
        elif any(word in all_text for word in ["悲伤", "离别", "思念"]):
            return "melancholic"
        elif any(word in all_text for word in ["欢乐", "庆祝", "开心"]):
            return "upbeat"
        else:
            return "ambient"
    
    async def _simulate_processing(self, min_ms: int, max_ms: int):
        """模拟处理延迟"""
        import asyncio
        delay = random.uniform(min_ms, max_ms) / 1000
        await asyncio.sleep(delay)
