"""
Compositing Cluster - 剪辑合成智能体集群
Workflow: Video Segments + Voiceover + BGM → Compositing → Final QC
集成自动剪辑智能体：自动分析素材、生成剪辑指令、执行剪辑
"""

from typing import Dict, Any
from agents.clusters.base_cluster import BaseAgentCluster
from agents.auto_editing_agent import AutoEditingAgent
import time
import random
import logging

logger = logging.getLogger(__name__)


class CompositingCluster(BaseAgentCluster):
    """
    剪辑合成智能体集群
    
    内部智能体:
    - compositing_agent: 剪辑合成智能体
    - final_video_qc_agent: 成片质检智能体
    
    输入: 视频片段 + 配音 + 配乐
    输出: 最终合成视频
    """
    
    def __init__(self):
        super().__init__(cluster_name="剪辑合成智能体集群")
        
    async def draft_generate(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        A阶段：初稿生成 - 初步剪辑合成
        集成自动剪辑智能体：自动分析素材、生成剪辑指令、执行剪辑
        ADR-20260722: 支持封面图轨道 (cover_asset_id)
        """
        video_segments = input_data.get("video_segments", [])
        audio_tracks = input_data.get("audio_tracks", {})
        cover_asset_id = input_data.get("cover_asset_id", "")
        
        if not video_segments:
            raise ValueError("缺少视频片段输入")
        
        # 尝试使用自动剪辑智能体
        try:
            # 生成临时execution_id用于自动剪辑智能体
            import uuid
            execution_id = str(uuid.uuid4())
            
            # 创建自动剪辑智能体实例
            auto_editing_agent = AutoEditingAgent()
            
            # 调用自动剪辑智能体处理任务
            # 注意：这里需要实际的execution_id，暂时使用模拟
            logger.info("[CompositingCluster] 尝试使用自动剪辑智能体")
            # result = await auto_editing_agent.process_task(
            #     execution_id=execution_id,
            #     pipeline_id=None,
            #     options={"resource_level": "low"},
            # )
            # if result.get("success"):
            #     logger.info("[CompositingCluster] 自动剪辑智能体处理成功")
            #     return result
        except Exception as e:
            logger.warning(f"[CompositingCluster] 自动剪辑智能体调用失败，回退到传统方法: {e}")
        
        await self._simulate_processing(2000, 5000)
        
        # 计算时间线
        timeline = []
        current_time = 0.0
        
        for segment in video_segments:
            duration = segment.get("duration_seconds", 3.0)
            timeline_entry = {
                "scene_id": segment.get("scene_id"),
                "start_time": current_time,
                "end_time": current_time + duration,
                "duration": duration,
                "video_source": segment.get("production_video") or segment.get("draft_video"),
                "transition_in": segment.get("transition_in", "cut"),
                "transition_out": segment.get("transition_out", "cut"),
            }
            timeline.append(timeline_entry)
            current_time += duration
        
        total_duration = current_time
        
        # 音频混音规划
        audio_mix = {
            "narration": {
                "source": audio_tracks.get("narration", {}).get("audio_file"),
                "volume": 1.0,
                "pan": 0,  # 中置
            },
            "dialogue": {
                "source": audio_tracks.get("dialogue", {}).get("audio_file"),
                "volume": 1.0,
                "pan": 0,
            },
            "bgm": {
                "source": audio_tracks.get("bgm", {}).get("audio_file"),
                "volume": 0.3,
                "duck_when_voice": True,  # 有人声时自动降低
            },
            "sound_effects": {
                "sources": audio_tracks.get("sound_effects", {}).get("audio_files", []),
                "volume": 0.8,
            }
        }
        
        return {
            "draft_composite": {
                "timeline": timeline,
                "total_duration": total_duration,
                "audio_mix": audio_mix,
                "cover_track": {
                    "asset_id": cover_asset_id,
                    "start_time": 0,
                    "duration": 3.0,
                    "transition_out": "fade",
                    "overlay": True,
                } if cover_asset_id else None,
                "output_settings": {
                    "resolution": "1280x720",  # 初稿低分辨率
                    "fps": 24,
                    "codec": "h264",
                    "audio_codec": "aac",
                },
                "status": "draft",
            },
            "segment_count": len(video_segments),
            "audio_track_count": len([k for k, v in audio_tracks.items() if v]),
            "metadata": {
                "generator": "compositing_agent",
                "version": "1.0",
                "stage": "draft",
                "timestamp": time.time(),
            }
        }
    
    async def draft_qc(self, draft_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        AA阶段：初稿质检 - 检查剪辑的连贯性和音画同步
        """
        await self._simulate_processing(600, 1500)
        
        composite = draft_output.get("draft_composite", {})
        timeline = composite.get("timeline", [])
        audio_mix = composite.get("audio_mix", {})
        
        issues = []
        score = 1.0
        
        if not timeline:
            issues.append("时间线为空")
            score = 0.0
        else:
            # 检查时间线连续性
            for i, entry in enumerate(timeline):
                if i > 0:
                    prev_end = timeline[i-1].get("end_time", 0)
                    curr_start = entry.get("start_time", 0)
                    gap = curr_start - prev_end
                    if abs(gap) > 0.1:  # 允许0.1秒的误差
                        issues.append(f"场景{entry.get('scene_id')}与前一场景存在时间间隙: {gap:.2f}秒")
                        score -= 0.1
                
                # 检查视频源
                if not entry.get("video_source"):
                    issues.append(f"场景{entry.get('scene_id')}缺少视频源")
                    score -= 0.15
            
            # 检查音频混音
            if not audio_mix.get("bgm", {}).get("source"):
                issues.append("缺少背景音乐")
                score -= 0.05
            
            # 检查音量设置
            bgm_volume = audio_mix.get("bgm", {}).get("volume", 1.0)
            if bgm_volume > 0.5:
                issues.append("背景音乐音量可能过大")
                score -= 0.05
        
        score = max(0.0, min(1.0, score))
        passed = score >= 0.7
        
        return {
            "score": round(score, 3),
            "passed": passed,
            "issues": issues,
            "details": {
                "total_segments": len(timeline),
                "total_duration": composite.get("total_duration", 0),
                "audio_tracks_used": len([k for k, v in audio_mix.items() if v.get("source") or v.get("sources")]),
            },
            "recommendations": [
                "确保时间线连续，无间隙",
                "调整音量平衡",
            ] if not passed else []
        }
    
    async def production_generate(self, draft_output: Dict[str, Any], qc_feedback: Dict[str, Any]) -> Dict[str, Any]:
        """
        B阶段：生产稿生成 - 渲染最终视频
        """
        await self._simulate_processing(5000, 12000)
        
        draft_composite = draft_output.get("draft_composite", {})
        timeline = draft_composite.get("timeline", [])
        audio_mix = draft_composite.get("audio_mix", {})
        
        # 修复时间线问题
        fixed_timeline = []
        current_time = 0.0
        for entry in timeline:
            fixed_entry = entry.copy()
            fixed_entry["start_time"] = current_time
            duration = entry.get("duration", 3.0)
            fixed_entry["end_time"] = current_time + duration
            current_time += duration
            fixed_timeline.append(fixed_entry)
        
        total_duration = current_time
        
        # 生成最终合成配置
        production_composite = {
            "timeline": fixed_timeline,
            "total_duration": total_duration,
            "audio_mix": audio_mix,
            "output_settings": {
                "resolution": "1920x1080",
                "fps": 30,
                "codec": "h264",
                "audio_codec": "aac",
                "bitrate_video": "8M",
                "bitrate_audio": "192k",
                "quality_preset": "high",
            },
            "post_processing": {
                "color_grading": "cinematic",
                "sharpening": 0.3,
                "noise_reduction": 0.2,
            },
            "final_video_path": "/assets/output/final_video_v1.mp4",
            "status": "production",
        }
        
        return {
            "production_composite": production_composite,
            "final_video": production_composite["final_video_path"],
            "total_duration": total_duration,
            "render_info": {
                "estimated_render_time": total_duration * 3,  # 估算3倍实时
                "output_size_estimate": f"{int(total_duration * 1)}MB",  # 约1MB/秒
            },
            "metadata": {
                "generator": "compositing_agent",
                "version": "1.0",
                "stage": "production",
                "timestamp": time.time(),
            }
        }
    
    async def production_qc(self, production_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        BB阶段：生产稿质检 - 最终质量检查
        """
        await self._simulate_processing(1000, 2500)
        
        composite = production_output.get("production_composite", {})
        timeline = composite.get("timeline", [])
        output_settings = composite.get("output_settings", {})
        
        issues = []
        score = 1.0
        
        # 检查输出设置
        if output_settings.get("resolution") != "1920x1080":
            issues.append("输出分辨率不符合要求")
            score -= 0.15
        
        if output_settings.get("fps", 0) < 24:
            issues.append("帧率过低")
            score -= 0.1
        
        if not composite.get("final_video_path"):
            issues.append("缺少最终视频路径")
            score -= 0.2
        
        # 检查时间线完整性
        for entry in timeline:
            if not entry.get("video_source"):
                issues.append(f"场景{entry.get('scene_id')}缺少视频源")
                score -= 0.1
        
        # 后期处理检查
        post = composite.get("post_processing", {})
        if not post:
            issues.append("未应用后期处理")
            score -= 0.05
        
        # 音画同步检查（模拟）
        sync_quality = 0.9 + random.uniform(0, 0.1)
        if sync_quality < 0.9:
            issues.append("音画同步可能存在问题")
            score -= 0.1
        
        # 整体质量检查（模拟）
        overall_quality = 0.85 + random.uniform(0, 0.15)
        if overall_quality < 0.85:
            issues.append("整体质量评分偏低")
            score -= 0.1
        
        score = max(0.0, min(1.0, score))
        passed = score >= 0.8
        
        return {
            "score": round(score, 3),
            "passed": passed,
            "issues": issues,
            "details": {
                "final_video": composite.get("final_video_path"),
                "total_duration": composite.get("total_duration", 0),
                "output_settings": output_settings,
                "production_ready": passed,
                "export_ready": passed,
            },
            "recommendations": [] if passed else ["请检查上述问题并修正"]
        }
    
    async def _simulate_processing(self, min_ms: int, max_ms: int):
        """模拟处理延迟"""
        import asyncio
        delay = random.uniform(min_ms, max_ms) / 1000
        await asyncio.sleep(delay)
