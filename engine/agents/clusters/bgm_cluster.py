"""
BGM Cluster - 配乐生成智能体集群
根据分镜脚本生成背景音乐
"""

from typing import Dict, Any
from agents.clusters.base_cluster import BaseAgentCluster
import time
import random


class BgmCluster(BaseAgentCluster):
    """
    配乐生成智能体集群
    输出: audio_assets.music（供 compositing 合并）
    """

    def __init__(self):
        super().__init__(cluster_name="配乐生成智能体集群", cluster_id="bgm_cluster")

    def _style(self, scenes: list) -> str:
        text = " ".join([str(s.get("description", "")) + str(s.get("dialogue", "")) for s in scenes]).lower()
        if any(w in text for w in ["紧张", "战斗", "追逐"]):
            return "tense"
        if any(w in text for w in ["浪漫", "爱情"]):
            return "romantic"
        if any(w in text for w in ["欢乐", "庆祝"]):
            return "upbeat"
        return "ambient"

    async def draft_generate(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        storyboard = input_data.get("storyboard", {})
        scenes = storyboard.get("scenes", [])
        if not scenes:
            raise ValueError("缺少分镜脚本输入")
        await self._simulate_processing(800, 2000)
        total = sum(s.get("duration_seconds", 3) for s in scenes)
        draft = {"bgm": {"style": self._style(scenes), "duration": total, "volume": 0.3, "status": "draft"}}
        return {"draft_audio_tracks": draft, "total_duration": total, "metadata": {"stage": "draft"}}

    async def draft_qc(self, draft_output: Dict[str, Any]) -> Dict[str, Any]:
        await self._simulate_processing(300, 800)
        bgm = (draft_output.get("draft_audio_tracks") or {}).get("bgm", {})
        score = 1.0 if bgm.get("style") else 0.6
        return {"score": min(1.0, score), "passed": score >= 0.7, "issues": [], "details": {}}

    async def production_generate(self, draft_output: Dict[str, Any], qc_feedback: Dict[str, Any]) -> Dict[str, Any]:
        await self._simulate_processing(1800, 4500)
        draft = (draft_output.get("draft_audio_tracks") or {}).get("bgm", {})
        music = {
            "audio_file": "/assets/audio/bgm_v1.mp3",
            "style": draft.get("style", "ambient"),
            "duration": draft.get("duration", 60),
            "volume": 0.3,
            "format": {"sample_rate": 44100, "channels": 2},
            "status": "production",
        }
        return {"production_audio_tracks": {"bgm": music}, "music": music, "metadata": {"stage": "production"}}

    async def production_qc(self, production_output: Dict[str, Any]) -> Dict[str, Any]:
        await self._simulate_processing(400, 1000)
        music = production_output.get("music") or (production_output.get("production_audio_tracks") or {}).get("bgm", {})
        score = 0.88 + random.uniform(0, 0.12)
        return {"score": round(score, 3), "passed": score >= 0.8, "issues": [], "details": {}}

    async def _simulate_processing(self, min_ms: int, max_ms: int):
        import asyncio
        await asyncio.sleep(random.uniform(min_ms, max_ms) / 1000)
