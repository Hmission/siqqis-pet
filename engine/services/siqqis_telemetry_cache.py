"""Background refresh for `/api/siqqis/telemetry` — read path is O(1) memory copy."""

from __future__ import annotations

import subprocess
import threading
import time
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

_SAMPLE_INTERVAL_SECONDS = 4.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _collect_telemetry() -> dict[str, Any]:
    try:
        import psutil

        cpu = psutil.cpu_percent(interval=0.1)
        mem = psutil.virtual_memory().percent
        disk = psutil.disk_usage("/").percent if hasattr(psutil, "disk_usage") else 0
    except Exception:
        cpu, mem, disk = 0, 0, 0

    gpu_info = "N/A"
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if r.returncode == 0 and r.stdout.strip():
            gpu_info = r.stdout.strip().split("\n")[0] + "%"
    except Exception:
        pass

    return {
        "cpu": cpu,
        "memory": mem,
        "disk": disk,
        "gpu": gpu_info,
        "generated_at": _now_iso(),
    }


class SiqqisTelemetryCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: dict[str, Any] = _collect_telemetry()
        self._thread: threading.Thread | None = None
        self._started = False

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
        self._thread = threading.Thread(target=self._run_loop, name="siqqis-telemetry-cache", daemon=True)
        self._thread.start()

    def _run_loop(self) -> None:
        while True:
            try:
                snap = _collect_telemetry()
                with self._lock:
                    self._latest = snap
            except Exception:
                pass
            time.sleep(_SAMPLE_INTERVAL_SECONDS)

    def get_snapshot(self, *, refresh: bool = False) -> dict[str, Any]:
        self.start()
        if refresh:
            snap = _collect_telemetry()
            with self._lock:
                self._latest = snap
            return deepcopy(snap)
        with self._lock:
            return deepcopy(self._latest)


_telemetry_singleton: SiqqisTelemetryCache | None = None
_telemetry_lock = threading.Lock()


def get_siqqis_telemetry_cache() -> SiqqisTelemetryCache:
    global _telemetry_singleton
    with _telemetry_lock:
        if _telemetry_singleton is None:
            _telemetry_singleton = SiqqisTelemetryCache()
        return _telemetry_singleton
