"""
GAP-05: 自进化闭环引擎 — evolution_objective + 效果回测 + 版本 lineage。

从被动经验沉淀(pitfall_kb)升级为主动进化：
设定目标 → 度量基线 → 自动优化 → 效果回测 → 达标确认/继续迭代。
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("king_console.evolution_engine")


def _asdict_safe(obj) -> dict:
    from dataclasses import asdict
    return json.loads(json.dumps(asdict(obj), default=lambda o: o.value if isinstance(o, Enum) else str(o)))


BASE_DIR = Path(__file__).resolve().parent.parent
EVOLUTION_DIR = BASE_DIR / "data" / "evolution"


class EvolutionStatus(str, Enum):
    ACTIVE = "active"
    MEASURING = "measuring"
    ACHIEVED = "achieved"
    STALLED = "stalled"
    CANCELLED = "cancelled"


@dataclass
class Measurement:
    timestamp: float
    value: float
    sample_size: int = 0
    note: str = ""


@dataclass
class EvolutionObjective:
    id: str
    metric_name: str
    description: str
    target_value: float
    direction: str = "lower_is_better"  # or "higher_is_better"
    baseline: Optional[Measurement] = None
    current: Optional[Measurement] = None
    history: List[Measurement] = field(default_factory=list)
    status: EvolutionStatus = EvolutionStatus.ACTIVE
    created_at: float = field(default_factory=time.time)
    lineage: List[str] = field(default_factory=list)

    @property
    def improvement_pct(self) -> float:
        if not self.baseline or not self.current:
            return 0.0
        if self.baseline.value == 0:
            return 0.0
        diff = self.baseline.value - self.current.value
        if self.direction == "higher_is_better":
            diff = -diff
        return round(diff / abs(self.baseline.value) * 100, 1)

    @property
    def is_achieved(self) -> bool:
        if not self.current:
            return False
        if self.direction == "lower_is_better":
            return self.current.value <= self.target_value
        return self.current.value >= self.target_value


class EvolutionEngine:
    """自进化闭环引擎。"""

    def __init__(self):
        EVOLUTION_DIR.mkdir(parents=True, exist_ok=True)
        self._objectives: Dict[str, EvolutionObjective] = {}
        self._load_all()

    def create_objective(
        self,
        metric_name: str,
        description: str,
        target_value: float,
        direction: str = "lower_is_better",
    ) -> EvolutionObjective:
        obj_id = f"evo_{metric_name}_{int(time.time())}"
        obj = EvolutionObjective(
            id=obj_id,
            metric_name=metric_name,
            description=description,
            target_value=target_value,
            direction=direction,
        )
        self._objectives[obj_id] = obj
        self._save(obj)
        return obj

    def measure(
        self,
        obj_id: str,
        measure_fn: Callable[[], float],
        sample_size: int = 0,
        note: str = "",
    ) -> Measurement:
        """对目标进行一次度量。"""
        obj = self._objectives.get(obj_id)
        if not obj:
            raise ValueError(f"目标不存在: {obj_id}")

        value = measure_fn()
        m = Measurement(
            timestamp=time.time(),
            value=round(value, 4),
            sample_size=sample_size,
            note=note,
        )

        if obj.baseline is None:
            obj.baseline = m
            obj.lineage.append(f"baseline={m.value}")

        obj.current = m
        obj.history.append(m)
        obj.lineage.append(f"measure={m.value}@{int(m.timestamp)}")

        if obj.is_achieved:
            obj.status = EvolutionStatus.ACHIEVED
            obj.lineage.append("achieved")

        self._save(obj)
        return m

    def check_progress(self, obj_id: str) -> Dict[str, Any]:
        """检查进化进度。"""
        obj = self._objectives.get(obj_id)
        if not obj:
            return {"ok": False, "error": "目标不存在"}

        return {
            "ok": True,
            "id": obj.id,
            "metric": obj.metric_name,
            "description": obj.description,
            "status": obj.status.value,
            "direction": obj.direction,
            "target": obj.target_value,
            "baseline": obj.baseline.value if obj.baseline else None,
            "current": obj.current.value if obj.current else None,
            "improvement_pct": obj.improvement_pct,
            "is_achieved": obj.is_achieved,
            "measurements": len(obj.history),
            "lineage_length": len(obj.lineage),
        }

    def detect_stall(self, obj_id: str, window: int = 5) -> bool:
        """检测进化是否停滞（最近 N 次度量无改善）。"""
        obj = self._objectives.get(obj_id)
        if not obj or len(obj.history) < window:
            return False

        recent = [m.value for m in obj.history[-window:]]
        if obj.direction == "lower_is_better":
            improving = recent[-1] < recent[0]
        else:
            improving = recent[-1] > recent[0]

        if not improving:
            obj.status = EvolutionStatus.STALLED
            obj.lineage.append(f"stalled@{int(time.time())}")
            self._save(obj)
            return True
        return False

    def dashboard(self) -> Dict[str, Any]:
        """进化仪表盘。"""
        objectives = []
        for obj in self._objectives.values():
            objectives.append({
                "id": obj.id,
                "metric": obj.metric_name,
                "status": obj.status.value,
                "target": obj.target_value,
                "current": obj.current.value if obj.current else None,
                "improvement_pct": obj.improvement_pct,
                "measurements": len(obj.history),
            })

        return {
            "total_objectives": len(self._objectives),
            "active": sum(1 for o in self._objectives.values() if o.status == EvolutionStatus.ACTIVE),
            "achieved": sum(1 for o in self._objectives.values() if o.status == EvolutionStatus.ACHIEVED),
            "stalled": sum(1 for o in self._objectives.values() if o.status == EvolutionStatus.STALLED),
            "objectives": objectives,
        }

    def list_active(self) -> List[Dict[str, Any]]:
        return [
            self.check_progress(oid)
            for oid, obj in self._objectives.items()
            if obj.status in (EvolutionStatus.ACTIVE, EvolutionStatus.MEASURING)
        ]

    def _save(self, obj: EvolutionObjective) -> None:
        try:
            path = EVOLUTION_DIR / f"{obj.id}.json"
            with open(path, "w", encoding="utf-8") as f:
                json.dump(_asdict_safe(obj), f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning("进化目标保存失败: %s", e)

    def _load_all(self) -> None:
        for p in EVOLUTION_DIR.glob("evo_*.json"):
            try:
                with open(p, encoding="utf-8") as f:
                    data = json.load(f)
                history = [Measurement(**m) for m in data.pop("history", [])]
                baseline = Measurement(**data.pop("baseline")) if data.get("baseline") else None
                current = Measurement(**data.pop("current")) if data.get("current") else None
                obj = EvolutionObjective(**data, history=history, baseline=baseline, current=current)
                self._objectives[obj.id] = obj
            except Exception as e:
                logger.warning("加载进化目标失败 %s: %s", p, e)


_engine: Optional[EvolutionEngine] = None


def get_evolution_engine() -> EvolutionEngine:
    global _engine
    if _engine is None:
        _engine = EvolutionEngine()
    return _engine
