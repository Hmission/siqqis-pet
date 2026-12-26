"""
硅炁 · 体征监护仪（vitals monitor）聚合 API

设计文档：docs/platform/SIQQIS_VITALS_MONITOR.md
仿生对照：docs/platform/NV_YAO_BIOMIMETIC_MAP.md §1 神经认知层 · 内感受行

三路体征：
- ECG（心电图）· 链路/进程心跳节律
  · 数据源：data/governance/cursor_link_health.json + data/governance/kernel_events.jsonl（最近 60 秒事件密度）
- EEG（脑电图）· 认知活动模式（δ/θ/α/β 四波段）
  · 数据源：data/session_context/active_snapshot.json（活动模式 + ctx 占用率）
- 超声（ultrasound / B 超）· 内部模块的炎症/热点切面
  · 数据源：data/agent_inbox/system_state.json#log_alerts

修改前置条件：
- 遵守 siqqis 薄聚合纪律：只读 JSON/JSONL，不下沉改底层
- 任何数据源缺失 → fallback 合成参数（data_source="synthetic"）· 前端始终可画
- 体征参数（bpm/bands/hotspots）由本 API 给出，**波形渲染**由前端负责（前端负责视觉连续性）

修改约束：
- 绝对不读 data/private/nv_yao_inner/（MR-02 心智隐私）
- 若 insula/inflammation probe 的脱敏聚合 snapshot 存在
  （data/governance/nv_yao_vitals_snapshot.json），允许合并其 ultrasound 增量

契约版本：1.0
"""

from __future__ import annotations

import json
import math
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter

from siqqis_core import binds
from utils.siqqis_data_sources import (
    choose_freshest_path,
    freshness_tier,
    hot_data_pick_root,
    source_meta,
)
from utils.env_bootstrap import bootstrap as _bootstrap
from utils.subconscious_files import session_file_path
from utils.writer_liveness import get_writer_kind

_bootstrap(verbose=False)

from utils.storage_roots import get_data_root
from utils.siqqis_data_sources import choose_freshest_path

_BASE_DIR = Path(__file__).resolve().parent.parent
_DATA_ROOT = get_data_root()
_LOCAL_DATA = _BASE_DIR / "data"
# 热根候选必须是「热数据根」_hot_data/data（与写方 ensure_hot_dir("data/<域>") 同构）；
# 直用 get_hot_data_root()（_hot_data 裸根）恒缺一层 data → 仅存热根的观测文件全 miss。
# 2026-09-21 根治：对齐 snapshot_core 先例（天体仪四连病灶同族漏网）。
_HOT_ROOT = hot_data_pick_root()


def _pick(*rel_parts: str) -> Path:
    """多根路径回退 · 新鲜度优先（NAS/本地/热数据三选一）。
    
    ADR-0165: 增加 _hot_data 候选路径。
    """
    return choose_freshest_path(Path(_DATA_ROOT), _LOCAL_DATA, *rel_parts, hot_data_root=_HOT_ROOT)


# 公共数据源（本协议只读这些）
_CURSOR_LINK_HEALTH = _pick("governance", "cursor_link_health.json")
_KERNEL_EVENTS = _pick("governance", "kernel_events.jsonl")
_ACTIVE_SNAPSHOT = _pick("session_context", "active_snapshot.json")
_ACTIVE_SNAPSHOT_MD = _pick("session_context", "active_snapshot.md")
_SYSTEM_STATE = _pick("agent_inbox", "system_state.json")
_GUARDIAN_HEARTBEAT = _pick("guardian", "heartbeat.jsonl")
_VITALS_SNAPSHOT = _pick("governance", "nv_yao_vitals_snapshot.json")

vitals_router = APIRouter()

_CONTRACT_VERSION = "1.0"


def _session_snapshot_path(session_id: str | None) -> Path:
    """Return the owning JSON snapshot without cross-session fallback."""
    return session_file_path(_ACTIVE_SNAPSHOT, session_id=session_id) if session_id else _ACTIVE_SNAPSHOT


def _session_snapshot_md_path(session_id: str | None) -> Path:
    return session_file_path(_ACTIVE_SNAPSHOT_MD, session_id=session_id) if session_id else _ACTIVE_SNAPSHOT_MD


def _iso_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _safe_read_json(path: Path) -> dict | None:
    try:
        if not path.exists():
            return None
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _safe_tail_jsonl(path: Path, limit: int = 60) -> list[dict]:
    try:
        if not path.exists():
            return []
        with path.open("r", encoding="utf-8") as fh:
            lines = fh.readlines()
        events: list[dict] = []
        for line in lines[-limit:]:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                events.append(obj)
        return events
    except OSError:
        return []


def _with_source_meta(payload: dict[str, Any], path: Path) -> dict[str, Any]:
    out = dict(payload)
    meta = source_meta(path, Path(_DATA_ROOT), _LOCAL_DATA)
    out.update(meta)
    out["freshness_tier"] = freshness_tier(meta.get("source_age_sec"))
    return out


def _build_top_level_freshness(*tracks: dict[str, Any]) -> dict[str, Any]:
    ages = [t.get("source_age_sec") for t in tracks if isinstance(t.get("source_age_sec"), int)]
    max_age = max(ages) if ages else None
    return {
        "max_source_age_sec": max_age,
        "freshness_tier": freshness_tier(max_age),
    }


# ─────────────────────────────────────────────────────────────
# ECG · 心电图（心跳节律）
# ─────────────────────────────────────────────────────────────


def _bpm_from_guardian(events: list[dict]) -> tuple[float | None, str | None]:
    """从 guardian/heartbeat.jsonl 的相邻 tick 时间差反推 BPM。

    guardian 守护心跳由 scripts/agent/guardian_daemon*.py 写入，schema:
    {"ts": "ISO8601Z", "pid": ..., "tick": N, "mode": "low_power|...", "host": "..."}
    采样间隔约 30 min（低功耗模式）· 但我们计算相邻 tick 时间差作为 RR 间期代理，
    再把 RR(秒) → BPM 并映射到 40..120 的合理区间（采集周期长 → BPM 偏低是预期）。

    返回 (bpm, last_beat_at_iso) 或 (None, None) 当证据不足时。"""
    if len(events) < 2:
        return None, None
    parsed: list[tuple[float, str]] = []
    for ev in events[-10:]:
        ts_str = ev.get("ts") or ev.get("timestamp")
        if not isinstance(ts_str, str):
            continue
        try:
            ev_ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00")).timestamp()
        except (TypeError, ValueError):
            continue
        parsed.append((ev_ts, ts_str))
    if len(parsed) < 2:
        return None, None
    parsed.sort(key=lambda p: p[0])
    # 取最近 5 次 RR 间期的均值（去掉异常长间隔，> 7200s 视为重启空窗）
    rrs: list[float] = []
    for i in range(1, len(parsed)):
        dt = parsed[i][0] - parsed[i - 1][0]
        if 0 < dt <= 7200:
            rrs.append(dt)
    if not rrs:
        return None, None
    rrs = rrs[-5:]
    avg_rr = sum(rrs) / len(rrs)
    # RR 很长（低功耗采样）时 BPM 自然低；映射到 40..90 的生理可观测区间
    bpm_raw = 60.0 / max(1.0, avg_rr)
    # 采集 RR 单位多为分钟级 → 乘放大因子映射到生理 BPM（保留"活着"信号）
    if avg_rr >= 60.0:
        # >= 1 分钟采样：视为"静息深呼吸"，映射 45..65
        bpm = 45.0 + min(20.0, 60.0 / avg_rr * 40.0)
    else:
        bpm = max(40.0, min(120.0, bpm_raw * 60.0))
    return round(bpm, 1), parsed[-1][1]


def _compute_ecg() -> dict[str, Any]:
    """
    从 cursor_link_health + kernel_events + guardian 心跳反推心跳节律。

    数据源优先级（多根回退 · 消除"NAS 不可达即全 synthetic"暗坑）：
    1. cursor_link_health.heartbeat_interval_seconds（若 writer 未来接通）
    2. kernel_events.jsonl 最近 60s 密度（治理事件流）
    3. **guardian/heartbeat.jsonl RR 间期**（守护进程真活源 · 当前唯一稳定 live）
    4. 都缺 → synthetic 60 bpm

    rhythm：
    - normal: bpm 55..90
    - tachycardia: bpm > 90（系统繁忙）
    - brady: bpm < 55（低活动 · 如夜枭时段）
    - arrhythmia: 若 alert >= 3 或 kernel_events 出现 error 密集
    """
    link_health = _safe_read_json(_CURSOR_LINK_HEALTH) or {}
    events = _safe_tail_jsonl(_KERNEL_EVENTS, limit=200)

    bpm: float | None = None
    source = "synthetic"
    pulse_strength = 0.6  # 默认静息
    last_beat_at: str | None = None
    selected_source = _CURSOR_LINK_HEALTH

    heartbeat_interval = link_health.get("heartbeat_interval_seconds")
    if isinstance(heartbeat_interval, (int, float)) and heartbeat_interval > 0:
        bpm = max(30.0, min(180.0, 60.0 / float(heartbeat_interval)))
        source = "live"
        pulse_strength = 0.8
        selected_source = _CURSOR_LINK_HEALTH

    if bpm is None and events:
        now_ts = time.time()
        recent_count = 0
        for ev in events:
            ts_str = ev.get("timestamp") or ev.get("ts") or ev.get("generated_at")
            if not ts_str:
                continue
            try:
                ev_ts = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00")).timestamp()
            except (TypeError, ValueError):
                continue
            if now_ts - ev_ts <= 60.0:
                recent_count += 1
        if recent_count > 0:
            bpm = max(40.0, min(120.0, float(recent_count) * 1.2 + 50.0))
            source = "mixed" if source == "live" else "derived"
            pulse_strength = min(1.0, 0.5 + recent_count / 40.0)
            selected_source = _KERNEL_EVENTS

    # Phase 1 新增 · 最关键的真活源：guardian 心跳
    if bpm is None:
        guardian_events = _safe_tail_jsonl(_GUARDIAN_HEARTBEAT, limit=20)
        g_bpm, g_last = _bpm_from_guardian(guardian_events)
        if g_bpm is not None:
            bpm = g_bpm
            source = "guardian_live"
            pulse_strength = 0.7
            last_beat_at = g_last
            selected_source = _GUARDIAN_HEARTBEAT

    if bpm is None:
        bpm = 60.0

    rhythm = "normal"
    if bpm > 90:
        rhythm = "tachycardia"
    elif bpm < 55:
        rhythm = "brady"

    error_hits = 0
    for ev in events[-40:]:
        sev = str(ev.get("severity") or ev.get("level") or "").lower()
        kind = str(ev.get("kind") or ev.get("type") or "").lower()
        if sev in ("error", "critical", "fatal") or "error" in kind or "fail" in kind:
            error_hits += 1
    if error_hits >= 3:
        rhythm = "arrhythmia"

    if last_beat_at is None and events:
        for ev in reversed(events):
            ts_str = ev.get("timestamp") or ev.get("ts") or ev.get("generated_at")
            if ts_str:
                last_beat_at = str(ts_str)
                break

    return _with_source_meta(
        {
            "bpm": round(bpm, 1),
            "rhythm": rhythm,
            "pulse_strength": round(pulse_strength, 3),
            "last_beat_at": last_beat_at,
            "recent_error_hits": error_hits,
            "data_source": source,
        },
        selected_source,
    )


# ─────────────────────────────────────────────────────────────
# EEG · 脑电图（认知活动模式）
# ─────────────────────────────────────────────────────────────

_EEG_MODE_BANDS: dict[str, dict[str, float]] = {
    "idle": {"delta": 0.55, "theta": 0.25, "alpha": 0.15, "beta": 0.05},
    "meditation": {"delta": 0.15, "theta": 0.45, "alpha": 0.30, "beta": 0.10},
    "responsive": {"delta": 0.10, "theta": 0.15, "alpha": 0.40, "beta": 0.35},
    "reasoning": {"delta": 0.05, "theta": 0.10, "alpha": 0.25, "beta": 0.60},
}


def _parse_active_snapshot_md(path: Path) -> dict | None:
    """解析 data/session_context/active_snapshot.md（心智续杯卡）。

    期望格式（见 .cursor/skills/session-mind/refresh/SKILL.md）：
        # 心智续杯卡 epoch=... cov=<float> age=<int>s resume=<bool>
        focus:<任务关键词> [bridge] ...
        fail:pressure=<low|mid|high> | arbiter=... | bias=...

        ## 决策(近3)
        - ...
        ...
        ## 下钻
        - ...

    返回字段：focus / pressure / arbiter / bias / cov / age_sec / epoch
    任一字段缺失不报错，尽量多抽取。缺省 → 返回 None。"""
    try:
        if not path.exists():
            return None
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    if not text.strip():
        return None
    out: dict[str, Any] = {}
    import re as _re

    header_m = _re.search(r"cov=([\d.]+)\s+age=(\d+)s", text)
    if header_m:
        try:
            out["cov"] = float(header_m.group(1))
            out["age_sec"] = int(header_m.group(2))
        except ValueError:
            pass
    epoch_m = _re.search(r"epoch=([0-9a-f]+)", text)
    if epoch_m:
        out["epoch"] = epoch_m.group(1)[:16]
    focus_m = _re.search(r"^focus:\s*(.+?)$", text, _re.MULTILINE)
    if focus_m:
        out["focus"] = focus_m.group(1).strip()[:200]
    pressure_m = _re.search(r"pressure=(\w+)", text)
    if pressure_m:
        out["pressure"] = pressure_m.group(1).lower()
    arbiter_m = _re.search(r"arbiter=([\w_]+)", text)
    if arbiter_m:
        out["arbiter"] = arbiter_m.group(1).lower()
    bias_m = _re.search(r"bias=([\w,\-_]+)", text)
    if bias_m:
        out["bias"] = bias_m.group(1).lower()
    return out or None


def _infer_eeg_mode_from_md(snap_md: dict) -> tuple[str, float | None]:
    """从 active_snapshot.md 解析出的字段 → (mode, ctx_util)。

    推断规则（启发式 · 保守优先 responsive）：
    - pressure=high + arbiter=move_with_checkpoints → reasoning（长程推理在跑）
    - focus 含 sleep/idle/rest → idle
    - focus 含 breath/meditation → meditation
    - bias 含 evidence_first / verified → reasoning
    - 默认 responsive
    ctx_util 从 cov（覆盖率）近似代理。"""
    focus = str(snap_md.get("focus", "")).lower()
    pressure = str(snap_md.get("pressure", "")).lower()
    bias = str(snap_md.get("bias", "")).lower()
    if "idle" in focus or "sleep" in focus or "dormant" in focus:
        return "idle", snap_md.get("cov")
    if "breath" in focus or "meditat" in focus or "rest" in focus:
        return "meditation", snap_md.get("cov")
    if pressure == "high" or "reason" in focus or "iter" in focus or "verified" in bias:
        return "reasoning", snap_md.get("cov")
    return "responsive", snap_md.get("cov")


def _compute_eeg(
    snapshot_path: Path | None = None,
    snapshot_md_path: Path | None = None,
) -> dict[str, Any]:
    """
    从 active_snapshot 反推认知模式 → 4 波段功率分布。

    数据源优先级（多根回退）：
    1. active_snapshot.json 结构化（若 writer 在跑）
    2. **active_snapshot.md 心智续杯卡解析**（当前真活源）
    3. 都缺 → synthetic

    波段语义（近似脑电分类）：
    - δ (delta) 0.5-4Hz：深睡 / 空闲
    - θ (theta) 4-8Hz：浅睡 / 冥想 / breath_loop 潜意识
    - α (alpha) 8-13Hz：放松清醒 / 对话响应
    - β (beta) 13-30Hz：专注思考 / 长程推理 / iter 执行

    缺失 → 默认 responsive（大王此刻正在看的状态）
    """
    json_source = snapshot_path or _ACTIVE_SNAPSHOT
    md_source = snapshot_md_path or _ACTIVE_SNAPSHOT_MD
    snap = _safe_read_json(json_source)
    mode = "responsive"
    source = "synthetic"
    selected_source = json_source
    ctx_util: float | None = None

    if snap:
        source = "derived_live"
        selected_source = json_source
        activity = str(snap.get("activity_mode") or snap.get("mode") or "").lower()
        phase = str(snap.get("phase") or "").lower()
        ctx_val = snap.get("ctx_utilization") or snap.get("ctx_used_ratio")
        if isinstance(ctx_val, (int, float)):
            ctx_util = max(0.0, min(1.0, float(ctx_val)))

        if "idle" in activity or "sleep" in activity or phase in ("idle", "dormant"):
            mode = "idle"
        elif "breath" in activity or "meditat" in activity or phase in ("rest", "breath"):
            mode = "meditation"
        elif "reason" in activity or "iter" in activity or phase in ("plan", "upgrade", "inspect", "reflect"):
            mode = "reasoning"
        elif ctx_util is not None and ctx_util > 0.6:
            mode = "reasoning"
        else:
            mode = "responsive"
    else:
        # Phase 2 新增 · 从心智续杯卡 md 解析
        snap_md = _parse_active_snapshot_md(md_source)
        if snap_md:
            source = "derived_md"
            selected_source = md_source
            mode, cov_hint = _infer_eeg_mode_from_md(snap_md)
            if isinstance(cov_hint, (int, float)):
                ctx_util = max(0.0, min(1.0, float(cov_hint)))

    bands = dict(_EEG_MODE_BANDS[mode])
    if ctx_util is not None:
        boost = min(0.25, max(0.0, (ctx_util - 0.5)) * 0.5)
        bands["beta"] = min(0.85, bands["beta"] + boost)
        bands["delta"] = max(0.02, bands["delta"] - boost * 0.6)
        total = sum(bands.values())
        if total > 0:
            bands = {k: round(v / total, 4) for k, v in bands.items()}

    dominant = max(bands.items(), key=lambda kv: kv[1])[0]
    missing_inputs = [] if ctx_util is not None else ["ctx_utilization"]
    quality_status = "missing" if source == "synthetic" else ("partial" if missing_inputs else "available")

    return _with_source_meta(
        {
            "bands": {k: round(v, 4) for k, v in bands.items()},
            "dominant": dominant,
            "mode": mode,
            "ctx_utilization": round(ctx_util, 3) if ctx_util is not None else None,
            "data_source": source,
            "measurement_kind": "synthetic" if source == "synthetic" else "derived",
            "quality": {
                "status": quality_status,
                "missing_inputs": missing_inputs,
                "method": "activity_mode_to_fixed_band_mapping",
            },
        },
        selected_source,
    )


# ─────────────────────────────────────────────────────────────
# 超声 · 模块炎症切面
# ─────────────────────────────────────────────────────────────

_MODULE_NAME_HINTS = ("module", "component", "source", "subsystem", "scope", "category")


def _extract_module_name(alert: dict) -> str:
    for key in _MODULE_NAME_HINTS:
        val = alert.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()[:40]
    code = alert.get("code") or alert.get("id") or ""
    if isinstance(code, str) and "." in code:
        return code.split(".")[0][:40]
    source_file = alert.get("file")
    if isinstance(source_file, str) and source_file.strip():
        return Path(source_file.strip()).stem[:40]
    return "unknown"


def _severity_to_score(sev: Any) -> float:
    if isinstance(sev, (int, float)):
        return max(0.0, min(1.0, float(sev)))
    s = str(sev or "").lower()
    return {
        "info": 0.1,
        "low": 0.2,
        "notice": 0.2,
        "warn": 0.4,
        "warning": 0.4,
        "medium": 0.5,
        "high": 0.7,
        "error": 0.75,
        "critical": 0.9,
        "fatal": 1.0,
    }.get(s, 0.3)


def _alert_writer_kind(alert: dict[str, Any]) -> str:
    explicit = alert.get("writer_kind")
    if explicit:
        return str(getattr(explicit, "value", explicit))
    source_file = alert.get("file")
    if isinstance(source_file, str) and source_file.strip():
        registered = get_writer_kind(source_file.strip().replace("\\", "/"))
        if registered is not None:
            return str(getattr(registered, "value", registered))
    return "unknown"


def _compute_ultrasound() -> dict[str, Any]:
    """
    从 system_state.log_alerts 聚合出"炎症热点"。

    - 每条 alert → 按 module 归并
    - severity 求 max（炎症就近原则）+ count 叠加
    - top 3 模块为热点输出
    - 若阶段 2 的 nv_yao_vitals_snapshot 存在 · 合并其 ultrasound_extra
    - ORDER-OBSERVABILITY-WRITER-003: 按 writer_kind 分类叠加 `writer_kind_breakdown`
      供前端分色展示（periodic/heartbeat = 橙色"偏离节律"，continuous = 红色"真死"，
      event_driven/on_demand 永不进 ultrasound）。炎症强度按 kind 权重折算：
        periodic      → ×0.5   （3× 阈值已是柔性边界 · 不算真病变）
        heartbeat     → ×1.0   （真心跳失联 · 保留原强度）
        continuous    → ×1.0   （未注册默认 · 保留原强度）
        event_driven/
        on_demand     → 自然不产生 stale alert · 不会出现在这里

    - ORDER-OBSERVABILITY-WRITER-004: 按 probe_status 叠加"静态契约 × 动态证据"二维加权
      + 新增摘要字段：
        dead_writers_count     → probe_status=="dead" 的 alert 数（真死 · 最急）
        suspect_writers_count  → probe_status=="unknown" 的 alert 数（psutil 盲 · 存疑）
        probe_status_breakdown → 四态分布 {alive, dead, unknown, n/a}
      probe 权重（叠加在 kind 权重之上 · 乘法结合）：
        dead          → ×1.5   （真死 · 放大炎症）
        alive         → ×0.3   （writer 活着暂无事件 · 压低成"背景音"）
        unknown/n/a   → ×1.0   （保守 · 不改）
    """
    state = _safe_read_json(_SYSTEM_STATE) or {}
    alerts = state.get("log_alerts") or state.get("alerts") or []
    if not isinstance(alerts, list):
        alerts = []

    source = "live" if state else "synthetic"
    selected_source = _SYSTEM_STATE
    bucket: dict[str, dict[str, Any]] = {}
    # ORDER-003 · kind 分类汇总
    writer_kind_breakdown: dict[str, int] = {}
    _KIND_WEIGHT = {"periodic": 0.5, "heartbeat": 1.0, "continuous": 1.0}
    # ORDER-004 · probe 分类汇总 + 计数
    probe_status_breakdown: dict[str, int] = {"alive": 0, "dead": 0, "unknown": 0, "n/a": 0}
    _PROBE_WEIGHT = {"dead": 1.5, "alive": 0.3, "unknown": 1.0, "n/a": 1.0}
    dead_writers_count = 0
    suspect_writers_count = 0
    unattributed_writers_count = 0
    suppressed_nonperiodic_stale_count = 0
    included_alerts_count = 0

    for raw in alerts:
        if not isinstance(raw, dict):
            continue
        mod = _extract_module_name(raw)
        sev_raw = _severity_to_score(raw.get("severity") or raw.get("level"))
        writer_kind = _alert_writer_kind(raw)
        probe_status = str(raw.get("probe_status") or "n/a")
        if str(raw.get("reason") or "").lower() == "stale" and writer_kind in {
            "event_driven",
            "on_demand",
        }:
            suppressed_nonperiodic_stale_count += 1
            continue
        included_alerts_count += 1
        # 复合权重：kind × probe · kind 处理行为模型 · probe 处理运行事实
        kind_weight = _KIND_WEIGHT.get(writer_kind, 1.0)
        probe_weight = _PROBE_WEIGHT.get(probe_status, 1.0)
        # clamp 到 [0, 1] · 保持 hotspot.severity 契约（下游 UI/test 假设 ≤ 1.0）
        sev = min(1.0, max(0.0, sev_raw * kind_weight * probe_weight))
        kind = str(raw.get("kind") or raw.get("type") or "alert")[:32]
        entry = bucket.setdefault(
            mod,
            {"module": mod, "severity": 0.0, "count": 0, "kinds": [], "source_files": []},
        )
        entry["severity"] = max(entry["severity"], sev)
        entry["count"] += 1
        if kind not in entry["kinds"]:
            entry["kinds"].append(kind)
        source_file = raw.get("file")
        if isinstance(source_file, str) and source_file and source_file not in entry["source_files"]:
            entry["source_files"].append(source_file)
        # 同步统计 writer_kind 分布
        writer_kind_breakdown[writer_kind] = writer_kind_breakdown.get(writer_kind, 0) + 1
        if writer_kind == "unknown":
            unattributed_writers_count += 1
        # 同步统计 probe_status 分布 + 真死/存疑计数
        if probe_status in probe_status_breakdown:
            probe_status_breakdown[probe_status] += 1
        else:
            probe_status_breakdown[probe_status] = 1
        if probe_status == "dead":
            dead_writers_count += 1
        elif probe_status == "unknown":
            suspect_writers_count += 1

    hotspots = sorted(bucket.values(), key=lambda e: (-e["severity"], -e["count"]))[:3]
    alerts_count = included_alerts_count

    inflammation_level = 0.0
    if hotspots:
        inflammation_level = min(1.0, sum(h["severity"] for h in hotspots) / max(1, len(hotspots)))

    snap_extra = _safe_read_json(_VITALS_SNAPSHOT)
    if isinstance(snap_extra, dict):
        extra = snap_extra.get("ultrasound_extra")
        if isinstance(extra, dict):
            extra_hotspots = extra.get("hotspots")
            if isinstance(extra_hotspots, list):
                seen = {h["module"] for h in hotspots}
                for eh in extra_hotspots:
                    if isinstance(eh, dict) and eh.get("module") not in seen:
                        hotspots.append(
                            {
                                "module": str(eh.get("module", "private"))[:40],
                                "severity": _severity_to_score(eh.get("severity")),
                                "count": int(eh.get("count", 1) or 1),
                                "kinds": list(eh.get("kinds", []))[:3],
                                "source_files": list(eh.get("source_files", []))[:5],
                                "private_aggregated": True,
                            }
                        )
                hotspots = hotspots[:5]
            extra_level = extra.get("inflammation_level")
            if isinstance(extra_level, (int, float)):
                inflammation_level = max(inflammation_level, min(1.0, float(extra_level)))
            source = "mixed" if source == "live" else "synthetic+private_snapshot"
            selected_source = _VITALS_SNAPSHOT

    return _with_source_meta(
        {
            "hotspots": hotspots,
            "alerts_count": alerts_count,
            "inflammation_level": round(inflammation_level, 3),
            "scan_phase": round((time.time() % 4.0) / 4.0, 3),
            "data_source": source,
            "writer_kind_breakdown": writer_kind_breakdown,
            # ORDER-004 · probe 双维度
            "probe_status_breakdown": probe_status_breakdown,
            "dead_writers_count": dead_writers_count,
            "suspect_writers_count": suspect_writers_count,
            "unattributed_writers_count": unattributed_writers_count,
            "suppressed_nonperiodic_stale_count": suppressed_nonperiodic_stale_count,
            "quality": {
                "status": "missing" if not state else ("partial" if unattributed_writers_count else "available"),
                "missing_inputs": ["writer_attribution"] if unattributed_writers_count else [],
            },
        },
        selected_source,
    )


# ─────────────────────────────────────────────────────────────
# 端点
# ─────────────────────────────────────────────────────────────


@vitals_router.get("/api/siqqis/vitals")
@binds(endpoint="GET /api/siqqis/vitals", agent="nv-yao", pipeline="vitals_aggregation")
async def siqqis_vitals(
    session_id: str | None = None,
    host: str | None = None,
) -> dict[str, Any]:
    """
    奴家体征监护仪 · 三路聚合。

    返回：{ecg, eeg, ultrasound, generated_at, contract_version}
    """
    try:
        ecg = _compute_ecg()
    except Exception as err:  # noqa: BLE001
        ecg = {"bpm": 60.0, "rhythm": "unknown", "pulse_strength": 0.5, "data_source": "error", "error": str(err)[:200]}
    try:
        eeg = _compute_eeg(
            _session_snapshot_path(session_id),
            _session_snapshot_md_path(session_id),
        )
    except Exception as err:  # noqa: BLE001
        eeg = {
            "bands": _EEG_MODE_BANDS["responsive"],
            "dominant": "alpha",
            "mode": "unknown",
            "data_source": "error",
            "measurement_kind": "unavailable",
            "quality": {"status": "error"},
            "error": str(err)[:200],
        }
    try:
        ultrasound = _compute_ultrasound()
    except Exception as err:  # noqa: BLE001
        ultrasound = {
            "hotspots": [],
            "alerts_count": 0,
            "inflammation_level": 0.0,
            "scan_phase": 0.0,
            "data_source": "error",
            "error": str(err)[:200],
        }

    return {
        "ecg": ecg,
        "eeg": eeg,
        "ultrasound": ultrasound,
        "freshness": _build_top_level_freshness(ecg, eeg, ultrasound),
        "generated_at": _iso_now(),
        "contract_version": _CONTRACT_VERSION,
        "scope": {"session_id": session_id, "host": host},
    }
