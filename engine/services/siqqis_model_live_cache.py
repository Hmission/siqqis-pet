"""Background refresh for `/api/siqqis/model-live` — avoids per-request full JSONL scan + httpx probes."""

from __future__ import annotations

import json
import datetime as dt
import threading
import time
from copy import deepcopy
from datetime import timezone
from pathlib import Path
from typing import Any

import httpx

from services.jsonl_tail import tail_text_lines
from services.model_usage_context import usage_log_entry_token_total
from utils.storage_roots import get_local_data_root

_SAMPLE_INTERVAL_SECONDS = 8.0
_USAGE_TAIL_LINES = 25_000
_COST_TAIL_LINES = 12_000


def _now_iso() -> str:
    return dt.datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _warming_payload() -> dict[str, Any]:
    today = dt.date.today().isoformat()
    return {
        "warming": True,
        "generated_at": _now_iso(),
        "models": [],
        "routing": {"strategy": "云端路由"},
        "total_calls_today": 0,
        "total_tokens_today": 0,
        "total_cost_today": 0.0,
        "avg_latency_ms": 0,
        "error_rate": 0.0,
        "usage_ledger": {
            "calls_tokens_today_file": "data/model_usage_unified.jsonl",
            "calls_tokens_token_rule": "usage_log_entry_token_total (prompt+completion 或 tokens/total_tokens)",
            "cost_today_file": f"data/cost/dispatch/costs/{today}.jsonl",
            "efficiency_scorecard_note": "7d 成本维见 efficiency_scorecard.json 的 usage_token_source / usage_cost_usd_source",
            "usage_scan": "tail_window",
        },
    }


def _collect_model_live_payload(data_root: Path) -> dict[str, Any]:
    """Same semantics as legacy inline handler; usage/today stats are derived from tail windows only."""
    models: list[dict[str, Any]] = []
    total_calls = 0
    total_tokens = 0
    errors = 0

    today = dt.date.today().isoformat()
    usage_file = data_root / "model_usage_unified.jsonl"

    if usage_file.exists():
        try:
            raw_lines = tail_text_lines(
                usage_file,
                max_lines=_USAGE_TAIL_LINES,
                max_read_bytes=min(48 * 1024 * 1024, max(2 * 1024 * 1024, _USAGE_TAIL_LINES * 400)),
            )
            for line in raw_lines:
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except Exception:
                    continue
                if not isinstance(entry, dict):
                    continue
                ts = entry.get("ts", "")
                if not (isinstance(ts, str) and ts.startswith(today)):
                    continue
                if not entry.get("task_type") and not entry.get("model"):
                    continue
                total_calls += 1
                total_tokens += usage_log_entry_token_total(entry)
                status = str(entry.get("status", "")).lower()
                has_failure_evidence = bool(
                    entry.get("error")
                    or status in {"error", "failed", "timeout"}
                    or (entry.get("provider") and entry.get("source") and entry.get("route"))
                )
                if entry.get("success") is False and has_failure_evidence:
                    errors += 1
        except Exception:
            pass

    cost_dir = data_root / "cost" / "dispatch" / "costs"
    cost_today = cost_dir / f"{today}.jsonl"
    total_cost = 0.0
    if cost_today.exists():
        try:
            cost_lines = tail_text_lines(
                cost_today,
                max_lines=_COST_TAIL_LINES,
                max_read_bytes=min(16 * 1024 * 1024, max(512 * 1024, _COST_TAIL_LINES * 120)),
            )
            for line in cost_lines:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                if isinstance(row, dict):
                    total_cost += float(row.get("cost_amount") or 0)
        except Exception:
            pass

    try:
        from api_gateway.config import get_config_manager

        config_mgr = get_config_manager()
        all_provider_configs = config_mgr.get_all_configs()
        for cfg in all_provider_configs:
            models.append(
                {
                    "model_id": cfg.default_model or cfg.provider_id,
                    "name": cfg.name or cfg.default_model or cfg.provider_id,
                    "provider": cfg.provider_id,
                    "role": getattr(cfg, "role", "general"),
                    "status": "online",
                }
            )
    except Exception:
        models = []

    model_ids = {m["model_id"]: i for i, m in enumerate(models)}
    try:
        with httpx.Client(timeout=0.4) as client:
            try:
                r = client.get("http://localhost:11434/api/tags")
                if r.status_code == 200:
                    data = r.json()
                    for m in data.get("models", []) or []:
                        name = m.get("name") or m.get("model") or "unknown"
                        if name in model_ids:
                            models[model_ids[name]]["status"] = "online"
                        else:
                            models.append(
                                {
                                    "model_id": name,
                                    "name": name,
                                    "provider": "ollama",
                                    "role": "本地推理",
                                    "status": "online",
                                    "source": "local_probe",
                                }
                            )
                            model_ids[name] = len(models) - 1
            except Exception:
                pass
            try:
                r = client.get("http://localhost:8001/v1/models")
                if r.status_code == 200:
                    data = r.json()
                    for m in data.get("data", []) or []:
                        mid = m.get("id", "unknown")
                        if mid in model_ids:
                            models[model_ids[mid]]["status"] = "online"
                        else:
                            models.append(
                                {
                                    "model_id": mid,
                                    "name": mid,
                                    "provider": "vllm",
                                    "role": "本地推理",
                                    "status": "online",
                                    "source": "local_probe",
                                }
                            )
                            model_ids[mid] = len(models) - 1
            except Exception:
                pass
    except Exception:
        pass

    local_online = sum(1 for m in models if m.get("status") == "online" and m.get("provider") in ("ollama", "vllm"))
    strategy = "混合路由（云端 + 本地）" if local_online > 0 else "云端路由"
    error_rate = round(errors / max(total_calls, 1) * 100, 1)

    return {
        "warming": False,
        "generated_at": _now_iso(),
        "models": models,
        "routing": {"strategy": strategy},
        "total_calls_today": total_calls,
        "total_tokens_today": total_tokens,
        "total_cost_today": round(total_cost, 2),
        "avg_latency_ms": 0,
        "error_rate": error_rate,
        "usage_ledger": {
            "calls_tokens_today_file": "data/model_usage_unified.jsonl",
            "calls_tokens_token_rule": "usage_log_entry_token_total (prompt+completion 或 tokens/total_tokens)",
            "cost_today_file": f"data/cost/dispatch/costs/{today}.jsonl",
            "efficiency_scorecard_note": "7d 成本维见 efficiency_scorecard.json 的 usage_token_source / usage_cost_usd_source",
            "usage_scan": "tail_window",
            "usage_tail_lines": _USAGE_TAIL_LINES,
        },
    }


class SiqqisModelLiveCache:
    def __init__(self, data_root: Path) -> None:
        self._data_root = data_root
        self._lock = threading.Lock()
        self._latest: dict[str, Any] = _warming_payload()
        self._thread: threading.Thread | None = None
        self._started = False

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
        self._thread = threading.Thread(target=self._run_loop, name="siqqis-model-live-cache", daemon=True)
        self._thread.start()

    def _run_loop(self) -> None:
        while True:
            try:
                snap = _collect_model_live_payload(self._data_root)
                with self._lock:
                    self._latest = snap
            except Exception:
                pass
            time.sleep(_SAMPLE_INTERVAL_SECONDS)

    def get_snapshot(self, *, refresh: bool = False) -> dict[str, Any]:
        self.start()
        if refresh:
            snap = _collect_model_live_payload(self._data_root)
            with self._lock:
                self._latest = snap
            return deepcopy(snap)
        with self._lock:
            return deepcopy(self._latest)


_model_live_singleton: SiqqisModelLiveCache | None = None
_model_live_lock = threading.Lock()


def get_siqqis_model_live_cache() -> SiqqisModelLiveCache:
    global _model_live_singleton
    with _model_live_lock:
        if _model_live_singleton is None:
            _model_live_singleton = SiqqisModelLiveCache(get_local_data_root())
        return _model_live_singleton
