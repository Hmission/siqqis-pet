"""硅炁态势快照缓存：后台刷新，读路径只读内存。"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
_SAMPLE_INTERVAL_SECONDS = 60.0      # ADR-0181: 15→60 降低子进程频率，峰值内存省 1.5-3GB
_SUBPROCESS_TIMEOUT_SECONDS = 15.0    # ADR-0181: 30→15 缩短子进程超时，防叠加


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _warming_payload() -> dict[str, Any]:
    return {
        "warming": True,
        "generated_at": _now_iso(),
        "governance": {},
        "711_maturity": {},
        "knowledge": {},
        "health": {},
        "inbox_pending": 0,
        "models_online": 0,
        "orrery_live": {
            "governanceScore": 0,
            "health711": 0,
            "alerts": 0,
            "recentExecutions": 0,
            "blockCount": 0,
            "inboxPending": 0,
            "modelsOnline": 0,
            "inspections": [],
            "mainBridgeIndex": {"status": "unknown", "liveMissingIndices": [], "snapshot": {}},
            "corePulse": {},
            "cmbDensity": 0.12,
            "cognitiveBase": {},
            "diagnostics": [],
            "kgTelemetry": {
                "schema": "siqqis_orrery_kg_telemetry.v1",
                "source": {"engine": "eng-kg-refresh", "builtAt": "", "freshness": "unknown", "sourceTier": "empty"},
                "graph": {
                    "nodes": 0,
                    "edges": 0,
                    "nodeTypes": {},
                    "relationFamilies": {},
                    "orphanNodes": 0,
                    "missingOwner": 0,
                },
                "trust": {
                    "shapeConforms": True,
                    "edgeMissingCount": 0,
                    "threeIronGaps": {"traceable": 0, "verifiable": 0, "accountable": 0},
                    "preflightVerdict": "unknown",
                },
                "celestial": {"starSamples": [], "linkSamples": [], "weatherEvents": []},
                "drilldown": {
                    "kgPage": "/settings/kg",
                    "fourGatesModes": ["status", "impact", "governance", "approval"],
                },
            },
            "living711Projection": {
                "schema": "siqqis_living_711_projection.v1",
                "overall": None,
                "posture": "unknown",
                "weakModules": [],
                "events": [],
                "source": "data/governance/711_maturity_scores.json",
            },
            "chainTides": {
                "schema": "siqqis_orrery_chain_tides.v1",
                "sourceTier": "unknown",
                "updatedAt": "",
                "chains": [],
            },
        },
    }


class SiqqisSnapshotCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: dict[str, Any] = _warming_payload()
        self._thread: threading.Thread | None = None
        self._started = False

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
            self._thread = threading.Thread(
                target=self._run_loop,
                name="siqqis-snapshot-cache",
                daemon=True,
            )
            self._thread.start()

    def _run_loop(self) -> None:
        while True:
            try:
                snapshot = self._collect_snapshot()
                with self._lock:
                    self._latest = snapshot
            except Exception:
                pass
            time.sleep(_SAMPLE_INTERVAL_SECONDS)

    def _collect_snapshot(self) -> dict[str, Any]:
        try:
            result = subprocess.run(
                [sys.executable, "scripts/agent/cognitive_map.py", "--brief"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_SUBPROCESS_TIMEOUT_SECONDS,
                cwd=str(BASE_DIR),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            payload = _warming_payload()
            payload["error"] = f"cognitive_map_timeout_{_SUBPROCESS_TIMEOUT_SECONDS}s"
            return payload
        if result.returncode != 0:
            payload = _warming_payload()
            payload["error"] = (result.stderr or "").strip() or "cognitive_map_failed"
            return payload
        raw_stdout = result.stdout or ""
        # cognitive_map.py 的 env_bootstrap / storage_roots 诊断日志可能泄漏到 stdout
        # 取第一个 { 作为 JSON 起始，兼容带前缀的输出
        json_start = raw_stdout.find("{")
        if json_start >= 0:
            raw_stdout = raw_stdout[json_start:]
        try:
            data = json.loads(raw_stdout)
        except json.JSONDecodeError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        data["warming"] = False
        data["generated_at"] = _now_iso()
        # ADR-0067 P2: live_scan 报 0 时做 git 仓库探活，防止 RC#1 假成功被传播到前端
        gov = data.get("governance") or {}
        if gov.get("uncommitted_refresh_trigger") == "live_scan" and gov.get("uncommitted") == 0:
            try:
                _chk = subprocess.run(
                    ["git", "-C", str(BASE_DIR), "rev-parse", "--show-toplevel"],
                    capture_output=True,
                    text=True,
                    timeout=5, encoding="utf-8", errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if _chk.returncode != 0:
                    data["_snapshot_warning"] = (
                        f"git rev-parse failed at {BASE_DIR}: {(_chk.stderr or '').strip()[:120]}; "
                        "uncommitted count may be stale (ADR-0067)"
                    )
            except Exception:
                pass
        try:
            from api_gateway.config import get_config_manager

            configs = get_config_manager().list_configs(enabled_only=True)
            data["models_online"] = len(configs)
        except Exception:
            data["models_online"] = 0
        try:
            from siqqis_core.services.kernel_orrery_service import build_orrery_live_payload

            data["orrery_live"] = build_orrery_live_payload(data)
        except Exception as sub_err:
            data["orrery_live"] = {
                "error": str(sub_err),
                "governanceScore": (data.get("governance") or {}).get("score", 0) or 0,
                "health711": (data.get("711_maturity") or {}).get("avg_pct", 0) or 0,
                "alerts": (data.get("health") or {}).get("active_alerts", 0) or 0,
                "recentExecutions": 0,
                "blockCount": 0,
                "inboxPending": data.get("inbox_pending", 0) or 0,
                "modelsOnline": data.get("models_online", 0) or 0,
                "inspections": [],
                "kgTelemetry": _warming_payload()["orrery_live"]["kgTelemetry"],
                "living711Projection": _warming_payload()["orrery_live"]["living711Projection"],
                "chainTides": _warming_payload()["orrery_live"]["chainTides"],
            }
        return data

    def get_snapshot(self, *, refresh: bool = False) -> dict[str, Any]:
        self.start()
        if refresh:
            snapshot = self._collect_snapshot()
            with self._lock:
                self._latest = snapshot
            return snapshot   # ADR-0181: 移除 deepcopy，零拷贝返回
        with self._lock:
            return self._latest  # ADR-0181: 移除 deepcopy，零拷贝返回


_cache_singleton: SiqqisSnapshotCache | None = None
_cache_lock = threading.Lock()


def get_siqqis_snapshot_cache() -> SiqqisSnapshotCache:
    global _cache_singleton
    with _cache_lock:
        if _cache_singleton is None:
            _cache_singleton = SiqqisSnapshotCache()
        return _cache_singleton
