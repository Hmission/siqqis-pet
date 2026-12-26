"""
Voiceover Cluster - 配音生成智能体集群
根据分镜脚本生成配音（旁白、对话）
"""

from typing import Dict, Any
from agents.clusters.base_cluster import BaseAgentCluster
import time
import random


class VoiceoverCluster(BaseAgentCluster):
    """
    配音生成智能体集群
    输出: audio_assets.voice_overs（供 compositing 合并）
    """

    def __init__(self):
        super().__init__(cluster_name="配音生成智能体集群", cluster_id="voiceover_cluster")

    async def draft_generate(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        storyboard = input_data.get("storyboard", {})
        scenes = storyboard.get("scenes", [])
        if not scenes:
            raise ValueError("缺少分镜脚本输入")
        await self._simulate_processing(800, 2000)
        narration_texts = []
        dialogue_texts = []
        for scene in scenes:
            d = scene.get("dialogue", "")
            if d:
                if "旁白" in d or "（旁白）" in d:
                    narration_texts.append(d)
                else:
                    dialogue_texts.append(d)
        draft = {
            "narration": {"texts": narration_texts, "voice_style": "professional", "status": "draft"},
            "dialogue": {"texts": dialogue_texts, "voices": ["male_1", "female_1"], "status": "draft"},
        }
        return {"draft_audio_tracks": draft, "total_duration": sum(s.get("duration_seconds", 3) for s in scenes), "metadata": {"stage": "draft"}}

    async def draft_qc(self, draft_output: Dict[str, Any]) -> Dict[str, Any]:
        await self._simulate_processing(300, 800)
        tracks = draft_output.get("draft_audio_tracks", {})
        score = 1.0 if (tracks.get("narration", {}).get("texts") or tracks.get("dialogue", {}).get("texts")) else 0.5
        return {"score": min(1.0, score), "passed": score >= 0.7, "issues": [], "details": {}}

    async def production_generate(self, draft_output: Dict[str, Any], qc_feedback: Dict[str, Any]) -> Dict[str, Any]:
        await self._simulate_processing(1500, 4000)
        draft = draft_output.get("draft_audio_tracks", {})
        production_tracks = {}
        for k in ("narration", "dialogue"):
            t = draft.get(k, {}).copy()
            t["audio_file"] = f"/assets/audio/voiceover_{k}_v1.wav"
            t["format"] = {"sample_rate": 44100, "channels": 1}
            t["status"] = "production"
            production_tracks[k] = t
        voice_overs = []
        for k, v in production_tracks.items():
            if isinstance(v, dict) and v.get("audio_file"):
                voice_overs.append({"source": k, "audio_file": v["audio_file"], "texts": v.get("texts", [])})
        return {
            "production_audio_tracks": production_tracks,
            "voice_overs": voice_overs,
            "metadata": {"stage": "production"},
        }

    async def production_qc(self, production_output: Dict[str, Any]) -> Dict[str, Any]:
        await self._simulate_processing(400, 1000)
        tracks = production_output.get("production_audio_tracks", {})
        score = 0.9 + random.uniform(0, 0.1)
        return {"score": round(score, 3), "passed": score >= 0.8, "issues": [], "details": {"track_count": len(tracks)}}

    async def _simulate_processing(self, min_ms: int, max_ms: int):
        import asyncio
        await asyncio.sleep(random.uniform(min_ms, max_ms) / 1000)
