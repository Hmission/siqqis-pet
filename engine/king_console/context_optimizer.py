"""
GAP-07: 711 上下文自进化 — 策略 A/B 测试 + 自动采纳优胜策略。

从静态配置升级为数据驱动的上下文注入策略优化。
chain_log 中的命中率/成功率反馈 → 自动调整 → A/B 对比 → 采纳。
"""
from __future__ import annotations

import json
import logging
import random
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("king_console.context_optimizer")

BASE_DIR = Path(__file__).resolve().parent.parent
OPTIMIZER_DIR = BASE_DIR / "data" / "context_optimizer"
STRATEGY_FILE = OPTIMIZER_DIR / "active_strategy.json"
EXPERIMENT_FILE = OPTIMIZER_DIR / "experiments.jsonl"


@dataclass
class ContextStrategy:
    """上下文注入策略。"""
    id: str
    name: str
    hot_size: int = 20
    warm_size: int = 50
    cold_size: int = 100
    pitfall_weight: float = 1.0
    chain_memory_depth: int = 3
    governance_detail: str = "summary"  # summary | full | minimal
    compress_threshold: int = 2000
    inject_agent_rules: bool = True
    inject_project_identity: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ExperimentRecord:
    """A/B 实验记录。"""
    experiment_id: str
    strategy_a: str
    strategy_b: str
    task_id: str
    assigned: str  # "A" or "B"
    success: bool = False
    duration_ms: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    timestamp: float = field(default_factory=time.time)


DEFAULT_STRATEGY = ContextStrategy(
    id="default_v1",
    name="默认策略",
    hot_size=20, warm_size=50, cold_size=100,
    pitfall_weight=1.0,
    chain_memory_depth=3,
    governance_detail="summary",
    compress_threshold=2000,
)


class ContextOptimizer:
    """上下文策略优化器。"""

    def __init__(self):
        OPTIMIZER_DIR.mkdir(parents=True, exist_ok=True)
        self._active_strategy = self._load_active()
        self._challenger: Optional[ContextStrategy] = None
        self._experiment_id: Optional[str] = None
        self._records: List[ExperimentRecord] = []

    def get_active_strategy(self) -> ContextStrategy:
        return self._active_strategy

    def apply_strategy(self, strategy: ContextStrategy) -> None:
        """应用新策略为当前活跃策略。"""
        self._active_strategy = strategy
        self._save_active(strategy)
        logger.info("上下文策略切换: %s", strategy.name)

    def start_experiment(
        self,
        challenger: ContextStrategy,
        min_samples: int = 50,
    ) -> str:
        """启动 A/B 实验：当前策略 vs 挑战者。"""
        self._challenger = challenger
        self._experiment_id = f"exp_{int(time.time())}"
        self._records = []
        logger.info("A/B 实验启动: %s vs %s (需 %d 样本)",
                     self._active_strategy.name, challenger.name, min_samples)
        return self._experiment_id

    def get_strategy_for_task(self, task_id: str) -> ContextStrategy:
        """为任务分配策略（A/B 随机分配或使用活跃策略）。"""
        if self._challenger and self._experiment_id:
            assigned = "B" if random.random() < 0.5 else "A"
            strategy = self._challenger if assigned == "B" else self._active_strategy
            self._records.append(ExperimentRecord(
                experiment_id=self._experiment_id,
                strategy_a=self._active_strategy.id,
                strategy_b=self._challenger.id,
                task_id=task_id,
                assigned=assigned,
            ))
            return strategy
        return self._active_strategy

    def record_outcome(
        self,
        task_id: str,
        success: bool,
        duration_ms: int = 0,
        cache_hits: int = 0,
        cache_misses: int = 0,
    ) -> None:
        """记录任务执行结果，用于 A/B 分析。"""
        for r in self._records:
            if r.task_id == task_id:
                r.success = success
                r.duration_ms = duration_ms
                r.cache_hits = cache_hits
                r.cache_misses = cache_misses
                self._append_experiment(r)
                break

    def analyze_experiment(self, min_samples: int = 50) -> Dict[str, Any]:
        """分析 A/B 实验结果。"""
        a_records = [r for r in self._records if r.assigned == "A" and r.duration_ms > 0]
        b_records = [r for r in self._records if r.assigned == "B" and r.duration_ms > 0]

        if len(a_records) < min_samples // 2 or len(b_records) < min_samples // 2:
            return {
                "ready": False,
                "a_count": len(a_records),
                "b_count": len(b_records),
                "min_needed": min_samples // 2,
            }

        a_success = sum(1 for r in a_records if r.success) / len(a_records)
        b_success = sum(1 for r in b_records if r.success) / len(b_records)
        a_avg_dur = sum(r.duration_ms for r in a_records) / len(a_records)
        b_avg_dur = sum(r.duration_ms for r in b_records) / len(b_records)
        a_hit_rate = (
            sum(r.cache_hits for r in a_records) /
            max(1, sum(r.cache_hits + r.cache_misses for r in a_records))
        )
        b_hit_rate = (
            sum(r.cache_hits for r in b_records) /
            max(1, sum(r.cache_hits + r.cache_misses for r in b_records))
        )

        composite_a = a_success * 0.5 + (1 - a_avg_dur / max(a_avg_dur, b_avg_dur, 1)) * 0.3 + a_hit_rate * 0.2
        composite_b = b_success * 0.5 + (1 - b_avg_dur / max(a_avg_dur, b_avg_dur, 1)) * 0.3 + b_hit_rate * 0.2

        winner = "B" if composite_b > composite_a * 1.05 else "A"

        return {
            "ready": True,
            "a_strategy": self._active_strategy.name,
            "b_strategy": self._challenger.name if self._challenger else "?",
            "a_count": len(a_records),
            "b_count": len(b_records),
            "a_success_rate": round(a_success, 3),
            "b_success_rate": round(b_success, 3),
            "a_avg_duration_ms": round(a_avg_dur),
            "b_avg_duration_ms": round(b_avg_dur),
            "a_hit_rate": round(a_hit_rate, 3),
            "b_hit_rate": round(b_hit_rate, 3),
            "composite_a": round(composite_a, 3),
            "composite_b": round(composite_b, 3),
            "winner": winner,
            "improvement_pct": round((composite_b - composite_a) / max(composite_a, 0.01) * 100, 1),
        }

    def auto_adopt(self, min_samples: int = 50) -> Dict[str, Any]:
        """自动采纳优胜策略。"""
        result = self.analyze_experiment(min_samples)
        if not result.get("ready"):
            return {"adopted": False, "reason": "样本不足", **result}

        if result["winner"] == "B" and self._challenger:
            old_name = self._active_strategy.name
            self.apply_strategy(self._challenger)
            self._challenger = None
            self._experiment_id = None
            return {
                "adopted": True,
                "old_strategy": old_name,
                "new_strategy": self._active_strategy.name,
                **result,
            }

        self._challenger = None
        self._experiment_id = None
        return {"adopted": False, "reason": "当前策略更优", **result}

    def suggest_variant(self) -> ContextStrategy:
        """基于当前策略生成变体（用于自动化 A/B 测试）。"""
        base = self._active_strategy
        variant = ContextStrategy(
            id=f"variant_{int(time.time())}",
            name=f"{base.name}_variant",
            hot_size=base.hot_size + random.choice([-5, 0, 5, 10]),
            warm_size=base.warm_size + random.choice([-10, 0, 10, 20]),
            cold_size=base.cold_size,
            pitfall_weight=round(base.pitfall_weight + random.choice([-0.2, 0, 0.2, 0.5]), 1),
            chain_memory_depth=max(1, base.chain_memory_depth + random.choice([-1, 0, 1])),
            governance_detail=random.choice(["summary", "full", "minimal"]),
            compress_threshold=base.compress_threshold + random.choice([-500, 0, 500]),
            inject_agent_rules=base.inject_agent_rules,
            inject_project_identity=base.inject_project_identity,
        )
        variant.hot_size = max(5, min(50, variant.hot_size))
        variant.warm_size = max(10, min(100, variant.warm_size))
        variant.pitfall_weight = max(0.1, min(3.0, variant.pitfall_weight))
        variant.compress_threshold = max(500, min(5000, variant.compress_threshold))
        return variant

    def _load_active(self) -> ContextStrategy:
        if STRATEGY_FILE.exists():
            try:
                with open(STRATEGY_FILE, encoding="utf-8") as f:
                    data = json.load(f)
                return ContextStrategy(**data)
            except Exception:
                pass
        return DEFAULT_STRATEGY

    def _save_active(self, strategy: ContextStrategy) -> None:
        try:
            with open(STRATEGY_FILE, "w", encoding="utf-8") as f:
                json.dump(strategy.to_dict(), f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning("策略保存失败: %s", e)

    def _append_experiment(self, record: ExperimentRecord) -> None:
        try:
            with open(EXPERIMENT_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")
        except Exception as e:
            logger.warning("实验记录写入失败: %s", e)


_optimizer: Optional[ContextOptimizer] = None


def get_context_optimizer() -> ContextOptimizer:
    global _optimizer
    if _optimizer is None:
        _optimizer = ContextOptimizer()
    return _optimizer
