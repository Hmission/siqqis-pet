"""
Video Segment Cluster - 视频片段智能体集群
Workflow: Scene Images + Storyboard → Video Prompt → QC → Video Gen → QC
"""

from typing import Dict, Any
from agents.clusters.base_cluster import BaseAgentCluster
import time
import random


class VideoSegmentCluster(BaseAgentCluster):
    """
    视频片段智能体集群
    
    内部智能体:
    - video_prompt_agent: 视频生成提示词智能体
    - video_prompt_qc_agent: 视频提示词质检智能体
    - video_gen_agent: 视频生成智能体
    - video_gen_qc_agent: 视频生成质检智能体
    
    输入: 场景画面 + 分镜脚本（时长信息）
    输出: 每个场景的视频片段
    """
    
    def __init__(self):
        super().__init__(cluster_name="视频片段智能体集群")
        
    async def draft_generate(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        A阶段：初稿生成 - 根据场景画面生成初步视频片段
        """
        scene_images = input_data.get("scene_images", [])
        storyboard = input_data.get("storyboard", {})
        scenes = storyboard.get("scenes", [])
        
        if not scene_images:
            raise ValueError("缺少场景画面输入")
        
        await self._simulate_processing(1500, 4000)
        
        # 生成每个场景的视频片段
        video_segments = []
        for i, scene_img in enumerate(scene_images):
            scene_id = scene_img.get("scene_id", i + 1)
            
            # 从分镜获取时长
            duration = 3.0  # 默认3秒
            for scene in scenes:
                if scene.get("scene_id") == scene_id:
                    duration = scene.get("duration_seconds", 3.0)
                    break
            
            segment = {
                "scene_id": scene_id,
                "source_image": scene_img.get("production_image") or scene_img.get("draft_image"),
                "duration_seconds": duration,
                "motion_settings": {
                    "type": "ken_burns",  # 默认Ken Burns效果
                    "start_zoom": 1.0,
                    "end_zoom": 1.1,
                    "direction": "right",
                },
                "transition_in": "fade",
                "transition_out": "cut",
                "draft_video": None,
                "format": {
                    "resolution": "1280x720",  # 初稿低分辨率
                    "fps": 24,
                    "codec": "h264",
                },
                "status": "draft",
            }
            video_segments.append(segment)
        
        total_duration = sum(s.get("duration_seconds", 3) for s in video_segments)
        
        return {
            "draft_video_segments": video_segments,
            "segment_count": len(video_segments),
            "total_duration": total_duration,
            "metadata": {
                "generator": "video_segment_agent",
                "version": "1.0",
                "stage": "draft",
                "timestamp": time.time(),
            }
        }
    
    async def draft_qc(self, draft_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        AA阶段：初稿质检 - 检查视频片段的参数和连贯性
        """
        await self._simulate_processing(600, 1500)
        
        segments = draft_output.get("draft_video_segments", [])
        
        issues = []
        score = 1.0
        
        if not segments:
            issues.append("未检测到任何视频片段")
            score = 0.0
        else:
            for segment in segments:
                scene_id = segment.get("scene_id")
                
                # 检查时长
                duration = segment.get("duration_seconds", 0)
                if duration < 1:
                    issues.append(f"片段{scene_id}时长过短: {duration}秒")
                    score -= 0.15
                elif duration > 30:
                    issues.append(f"片段{scene_id}时长过长: {duration}秒")
                    score -= 0.1
                
                # 检查源画面
                if not segment.get("source_image"):
                    issues.append(f"片段{scene_id}缺少源画面")
                    score -= 0.2
                
                # 检查动效设置
                if not segment.get("motion_settings"):
                    issues.append(f"片段{scene_id}缺少动效设置")
                    score -= 0.1
            
            # 检查总时长
            total_duration = draft_output.get("total_duration", 0)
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
                "total_segments": len(segments),
                "total_duration": draft_output.get("total_duration", 0),
            },
            "recommendations": [
                "确保每个片段都有有效的源画面",
                "片段时长建议在2-15秒之间",
            ] if not passed else []
        }
    
    async def production_generate(self, draft_output: Dict[str, Any], qc_feedback: Dict[str, Any]) -> Dict[str, Any]:
        """
        B阶段：生产稿生成 - 渲染高质量视频片段
        """
        await self._simulate_processing(3000, 8000)
        
        draft_segments = draft_output.get("draft_video_segments", [])
        
        # 生成生产级视频片段
        production_segments = []
        for draft_seg in draft_segments:
            prod_seg = draft_seg.copy()
            prod_seg["motion_settings"] = draft_seg.get("motion_settings", {}).copy()
            
            scene_id = prod_seg.get("scene_id", 0)
            
            # 升级到生产质量
            prod_seg["format"] = {
                "resolution": "1920x1080",
                "fps": 30,
                "codec": "h264",
                "bitrate": "8M",
            }
            
            # 优化动效
            motion = prod_seg["motion_settings"]
            motion["smoothing"] = "ease-in-out"
            motion["quality"] = "high"
            
            # 添加生产级信息
            prod_seg["production_video"] = f"/assets/videos/segment_{scene_id}_v1.mp4"
            prod_seg["render_time_estimate"] = prod_seg.get("duration_seconds", 3) * 2  # 估算渲染时间
            prod_seg["status"] = "production"
            
            production_segments.append(prod_seg)
        
        total_duration = sum(s.get("duration_seconds", 3) for s in production_segments)
        
        return {
            "production_video_segments": production_segments,
            "segment_count": len(production_segments),
            "total_duration": total_duration,
            "output_format": "1920x1080@30fps",
            "metadata": {
                "generator": "video_segment_agent",
                "version": "1.0",
                "stage": "production",
                "timestamp": time.time(),
            }
        }
    
    async def production_qc(self, production_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        BB阶段：生产稿质检 - 最终质量检查
        """
        await self._simulate_processing(800, 2000)
        
        segments = production_output.get("production_video_segments", [])
        
        issues = []
        score = 1.0
        
        required_fields = ["production_video", "format", "motion_settings"]
        
        for segment in segments:
            scene_id = segment.get("scene_id")
            
            missing = [f for f in required_fields if f not in segment]
            if missing:
                issues.append(f"片段{scene_id}缺少生产级字段: {', '.join(missing)}")
                score -= 0.15
            
            # 检查分辨率
            fmt = segment.get("format", {})
            if fmt.get("resolution") != "1920x1080":
                issues.append(f"片段{scene_id}分辨率不符合要求")
                score -= 0.1
            
            # 检查帧率
            if fmt.get("fps", 0) < 24:
                issues.append(f"片段{scene_id}帧率过低")
                score -= 0.1
            
            # 状态检查
            if segment.get("status") != "production":
                issues.append(f"片段{scene_id}状态不是production")
                score -= 0.05
        
        # 转场流畅性检查（模拟）
        if len(segments) > 1:
            transition_quality = 0.85 + random.uniform(0, 0.15)
            if transition_quality < 0.8:
                issues.append("片段之间转场不够流畅")
                score -= 0.1
        
        score = max(0.0, min(1.0, score))
        passed = score >= 0.8
        
        return {
            "score": round(score, 3),
            "passed": passed,
            "issues": issues,
            "details": {
                "total_segments": len(segments),
                "total_duration": production_output.get("total_duration", 0),
                "output_format": production_output.get("output_format"),
                "production_ready": passed,
            },
            "recommendations": [] if passed else ["请检查上述问题并修正"]
        }
    
    async def _simulate_processing(self, min_ms: int, max_ms: int):
        """模拟处理延迟"""
        import asyncio
        delay = random.uniform(min_ms, max_ms) / 1000
        await asyncio.sleep(delay)
