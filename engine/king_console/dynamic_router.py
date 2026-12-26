"""
GAP-06: 动态自治调度 — 基于历史 chain_log 数据动态选择最优智能体+模型。

从规则关键词匹配升级为数据驱动的智能路由。
"""
from __future__ import annotations

import json
import logging
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("king_console.dynamic_router")

BASE_DIR = Path(__file__).resolve().parent.parent
CHAIN_LOGS_DIR = BASE_DIR / "data" / "chain_logs"
PROFILE_CACHE = BASE_DIR / "data" / "agent_profiles.json"

MIN_SAMPLE_SIZE = 20


class AgentProfile:
    """智能体能力画像：基于历史数据的动态统计。"""

    def __init__(self, agent_id: str):
        self.agent_id = agent_id
        self.total_tasks = 0
        self.success_count = 0
        self.avg_duration_ms = 0.0
        self.avg_tokens = 0.0
        self.task_type_stats: Dict[str, Dict[str, Any]] = {}
        self.last_updated = 0.0

    @property
    def success_rate(self) -> float:
        return self.success_count / self.total_tasks if self.total_tasks > 0 else 0.0

    @property
    def has_enough_data(self) -> bool:
        return self.total_tasks >= MIN_SAMPLE_SIZE

    def score(self, task_type: str = "") -> float:
        """综合评分：成功率 * 0.6 + 效率 * 0.3 + 成本 * 0.1"""
        if self.total_tasks == 0:
            return 0.5

        type_stats = self.task_type_stats.get(task_type) if task_type else None

        if type_stats and type_stats.get("total", 0) >= 5:
            sr = type_stats.get("success_rate", 0.5)
            avg_dur = type_stats.get("avg_duration_ms", 10000)
        else:
            sr = self.success_rate
            avg_dur = self.avg_duration_ms

        efficiency = max(0, 1.0 - (avg_dur / 60000))
        cost_score = max(0, 1.0 - (self.avg_tokens / 50000))

        return sr * 0.6 + efficiency * 0.3 + cost_score * 0.1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "total_tasks": self.total_tasks,
            "success_count": self.success_count,
            "success_rate": round(self.success_rate, 3),
            "avg_duration_ms": round(self.avg_duration_ms),
            "avg_tokens": round(self.avg_tokens),
            "task_type_stats": self.task_type_stats,
            "last_updated": self.last_updated,
        }


class DynamicRouter:
    """数据驱动的智能路由器。"""

    def __init__(self):
        self._profiles: Dict[str, AgentProfile] = {}
        self._last_rebuild = 0.0
        self._rebuild_interval = 300

    def select_agent(
        self,
        task_type: str,
        candidates: List[str],
        keyword_match: str = "",
    ) -> Tuple[str, Dict[str, Any]]:
        """动态选择最优智能体。

        Args:
            task_type: 任务类型 (recon/coding/debug/...)
            candidates: 候选智能体 ID 列表
            keyword_match: 关键词匹配的默认智能体（规则兜底）

        Returns:
            (selected_agent_id, decision_log)
        """
        self._maybe_rebuild()

        if not candidates:
            return keyword_match, {"method": "fallback_no_candidates"}

        scored = []
        for agent_id in candidates:
            profile = self._profiles.get(agent_id)
            if profile and profile.has_enough_data:
                s = profile.score(task_type)
                scored.append((agent_id, s, "dynamic"))
            else:
                scored.append((agent_id, 0.5, "default"))

        scored.sort(key=lambda x: x[1], reverse=True)

        has_dynamic = any(m == "dynamic" for _, _, m in scored)
        if has_dynamic:
            selected = scored[0][0]
            method = "dynamic"
        elif keyword_match and keyword_match in candidates:
            selected = keyword_match
            method = "keyword_fallback"
        else:
            selected = scored[0][0]
            method = "default"

        decision = {
            "method": method,
            "selected": selected,
            "scores": {a: round(s, 3) for a, s, _ in scored[:5]},
            "keyword_match": keyword_match,
        }

        logger.info("动态路由: task=%s selected=%s method=%s", task_type, selected, method)
        return selected, decision

    def get_profiles(self) -> Dict[str, Dict[str, Any]]:
        self._maybe_rebuild()
        return {k: v.to_dict() for k, v in self._profiles.items()}

    def get_profile(self, agent_id: str) -> Optional[Dict[str, Any]]:
        self._maybe_rebuild()
        p = self._profiles.get(agent_id)
        return p.to_dict() if p else None

    def _maybe_rebuild(self) -> None:
        now = time.time()
        if now - self._last_rebuild < self._rebuild_interval:
            return
        self._rebuild_profiles()
        self._last_rebuild = now

    def _rebuild_profiles(self) -> None:
        """从 chain_logs 重建智能体画像。"""
        profiles: Dict[str, AgentProfile] = {}
        type_accum: Dict[str, Dict[str, list]] = defaultdict(lambda: defaultdict(list))

        log_files = sorted(CHAIN_LOGS_DIR.glob("*.jsonl"))[-30:]

        for log_file in log_files:
            try:
                with open(log_file, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        entry = json.loads(line)
                        agent_id = entry.get("agent_id", "")
                        if not agent_id:
                            continue

                        if agent_id not in profiles:
                            profiles[agent_id] = AgentProfile(agent_id)
                        p = profiles[agent_id]
                        p.total_tasks += 1
                        if entry.get("status") == "success":
                            p.success_count += 1

                        dur = entry.get("duration_ms", 0)
                        tokens = entry.get("usage", {}).get("total_tokens", 0)
                        p.avg_duration_ms += dur
                        p.avg_tokens += tokens

                        tt = entry.get("task_type", "")
                        if tt:
                            type_accum[agent_id][tt].append({
                                "ok": entry.get("status") == "success",
                                "dur": dur,
                            })

            except Exception as e:
                logger.warning("解析链路日志失败 %s: %s", log_file, e)

        for aid, p in profiles.items():
            if p.total_tasks > 0:
                p.avg_duration_ms /= p.total_tasks
                p.avg_tokens /= p.total_tasks
            p.last_updated = time.time()

            for tt, records in type_accum.get(aid, {}).items():
                total = len(records)
                success = sum(1 for r in records if r["ok"])
                avg_dur = sum(r["dur"] for r in records) / total if total else 0
                p.task_type_stats[tt] = {
                    "total": total,
                    "success_rate": round(success / total, 3) if total else 0,
                    "avg_duration_ms": round(avg_dur),
                }

        self._profiles = profiles
        self._save_cache()

    def _save_cache(self) -> None:
        try:
            data = {k: v.to_dict() for k, v in self._profiles.items()}
            PROFILE_CACHE.parent.mkdir(parents=True, exist_ok=True)
            with open(PROFILE_CACHE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning("画像缓存保存失败: %s", e)


_router: Optional[DynamicRouter] = None


def get_dynamic_router() -> DynamicRouter:
    global _router
    if _router is None:
        _router = DynamicRouter()
    return _router
