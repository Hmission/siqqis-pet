"""
体征阈值告警检查器 —— 将装饰性体征（ECG/EEG/B超）升格为告警源。

工作流：
1. GET /api/siqqis/vitals 获取实时体征
2. 按阈值检查（ECG 心动过速/过缓/心律失常 · EEG 波段异常 · B超炎症）
3. 超限 → 追加到 data/governance/log_alerts.jsonl
4. 治理巡检写入 system_state.json#log_alerts → 前端 B 超面板可见

写入契约（与 log_alerts.jsonl 现有格式兼容）：
  {
    "timestamp": "<ISO UTC>",
    "source": "vitals_alert_checker",
    "kind": "<ECG|EEG|ULTRASOUND>",
    "severity": "<info|warn|error|critical>",
    "module": "<vitals.ECG|vitals.EEG|vitals.ultrasound>",
    "writer_kind": "periodic",
    "title": "<摘要>",
    "body": "<详细描述>",
    "current_value": <数值>,
    "threshold": <触发阈值>,
  }

节流：
- 同一 alert_key（module+kind）在节流窗口（默认 600s）内不再重复写
- 这样告警文件不会因每轮巡检翻倍，但告警消失后恢复不会立即重复
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(_BASE_DIR) not in sys.path:
    sys.path.insert(0, str(_BASE_DIR))

LOG_ALERTS_PATH = _BASE_DIR / "data" / "governance" / "log_alerts.jsonl"

# 节流窗口（秒）：同一 alert_key 在窗口内不重复写入
_THROTTLE_SEC = 600

# ── 阈值常量（基于实际采集的静息基线调优） ──
# 实际基线（2026-05-15 采集）：BPM≈53.7, α=0.40, β=0.35, δ=0.10, θ=0.15, 炎症=0.40
#
# 设计哲学：告警应反映"偏离正常模式的异常"，而非绝对值比较
# - BPM 基线 54: 静息低功耗 = 正常，活跃时 BPM 上升
# - EEG 基线 α=0.40: 健康专注态
# - 炎症基线 0.40: 来自 stale-file 告警的背景炎症
_ECG_BPM_HIGH = 100  # 心动过速：接近 2× 基线
_ECG_BPM_LOW = 40  # 心动过缓：低于基线 30%
_ECG_ERROR_HITS_WARN = 3  # 心律失常：≥3 次错误事件
_ECG_BPM_CRITICAL_LOW = 25  # 危重过缓：接近停跳
_ECG_BPM_CRITICAL_HIGH = 130  # 危重过速：异常峰值

_EEG_ALPHA_MIN = 0.20  # α 过低（< 基线一半，提示应激）
_EEG_BETA_HIGH = 0.60  # β 过高（基线 0.35，> 0.60 = 过度激活）
_EEG_DELTA_HIGH = 0.40  # δ 过高（基线 0.10，> 0.40 = 异常慢波）
_EEG_THETA_HIGH = 0.40  # θ 过高（基线 0.15，> 0.40 = 注意力涣散）

_US_HOTSPOT_SEV_WARN = 0.5  # 热点炎症警告
_US_HOTSPOT_SEV_ERROR = 0.75  # 热点严重炎症
_US_INFLAMMATION_HIGH = 0.60  # 整体炎症偏高（基线 0.40）
_US_INFLAMMATION_CRITICAL = 0.80  # 炎症危重

# W34 体检修复：母仓服务面 2026-09 已统一 8888（大王定调）；8001 为产品仓主
# 服务端口（母仓未起）——旧值致 vitals 告警链长期空转（daemon 周期 fetch 被拒 10061）。
_VITALS_API_URL = "http://127.0.0.1:8888/api/siqqis/vitals"
_TIMEOUT_SEC = 10


# ── 节流状态（进程级缓存） ──
_throttle: dict[str, float] = {}  # alert_key -> last_write_ts


def _fetch_vitals_json(timeout: int = _TIMEOUT_SEC) -> dict[str, Any] | None:
    """调用 vitals API 取回实时体征字典。"""
    import urllib.request

    try:
        r = urllib.request.urlopen(_VITALS_API_URL, timeout=timeout)
        return json.loads(r.read().decode("utf-8"))
    except Exception as exc:
        print(f"[vitals_alert_checker] fetch failed: {exc}", file=sys.stderr)
        return None


def _is_throttled(alert_key: str) -> bool:
    now = time.monotonic()
    last = _throttle.get(alert_key, 0.0)
    return (now - last) < _THROTTLE_SEC


def _touch_throttle(alert_key: str) -> None:
    _throttle[alert_key] = time.monotonic()


def _write_log_alert(rec: dict[str, Any]) -> None:
    """追加一条告警到 log_alerts.jsonl。"""
    alert_key = f"{rec.get('module','?')}/{rec.get('kind','?')}"
    if _is_throttled(alert_key):
        return
    rec.setdefault("timestamp", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + "Z")
    rec.setdefault("source", "vitals_alert_checker")
    rec.setdefault("writer_kind", "periodic")
    LOG_ALERTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(LOG_ALERTS_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        _touch_throttle(alert_key)
    except OSError as exc:
        print(f"[vitals_alert_checker] write failed: {exc}", file=sys.stderr)


# ── ECG 检查 ──
def _check_ecg(vitals: dict[str, Any]) -> None:
    ecg = vitals.get("ecg") or {}
    bpm = ecg.get("bpm")
    rhythm = ecg.get("rhythm", "normal")
    error_hits = ecg.get("recent_error_hits", 0)
    if not isinstance(bpm, (int, float)):
        return

    if bpm >= _ECG_BPM_CRITICAL_HIGH:
        sev = "critical" if bpm >= 130 else "error"
        _write_log_alert({
            "kind": "ECG_CRITICAL_TACHYCARDIA",
            "severity": sev,
            "module": "vitals.ECG",
            "title": f"心电图：极速心动过速 {bpm:.0f} bpm",
            "body": f"心率 {bpm:.0f} bpm，超过危重阈值 {_ECG_BPM_CRITICAL_HIGH}。节律={rhythm}。",
            "current_value": bpm,
            "threshold": _ECG_BPM_CRITICAL_HIGH,
        })
    elif bpm >= _ECG_BPM_HIGH:
        _write_log_alert({
            "kind": "ECG_TACHYCARDIA",
            "severity": "warn",
            "module": "vitals.ECG",
            "title": f"心电图：心动过速 {bpm:.0f} bpm",
            "body": f"心率 {bpm:.0f} bpm，超过阈值 {_ECG_BPM_HIGH}。节律={rhythm}。",
            "current_value": bpm,
            "threshold": _ECG_BPM_HIGH,
        })

    if bpm <= _ECG_BPM_CRITICAL_LOW:
        sev = "critical" if bpm <= 30 else "error"
        _write_log_alert({
            "kind": "ECG_CRITICAL_BRADYCARDIA",
            "severity": sev,
            "module": "vitals.ECG",
            "title": f"心电图：极度过缓 {bpm:.0f} bpm",
            "body": f"心率 {bpm:.0f} bpm，低于危重阈值 {_ECG_BPM_CRITICAL_LOW}。节律={rhythm}。",
            "current_value": bpm,
            "threshold": _ECG_BPM_CRITICAL_LOW,
        })
    elif bpm <= _ECG_BPM_LOW:
        _write_log_alert({
            "kind": "ECG_BRADYCARDIA",
            "severity": "warn",
            "module": "vitals.ECG",
            "title": f"心电图：心动过缓 {bpm:.0f} bpm",
            "body": f"心率 {bpm:.0f} bpm，低于阈值 {_ECG_BPM_LOW}。节律={rhythm}。",
            "current_value": bpm,
            "threshold": _ECG_BPM_LOW,
        })

    if rhythm == "arrhythmia":
        _write_log_alert({
            "kind": "ECG_ARRHYTHMIA",
            "severity": "error",
            "module": "vitals.ECG",
            "title": f"心电图：心律失常（{error_hits} 次错误）",
            "body": f"近期错误事件 {error_hits} 次≥{_ECG_ERROR_HITS_WARN}，节律标记为 arrhythmia。",
            "current_value": error_hits,
            "threshold": _ECG_ERROR_HITS_WARN,
        })


# ── EEG 检查 ──
def _check_eeg(vitals: dict[str, Any]) -> None:
    eeg = vitals.get("eeg") or {}
    bands = eeg.get("bands") or {}
    dominant = eeg.get("dominant", "")

    alpha = bands.get("alpha", 0)
    beta = bands.get("beta", 0)
    delta = bands.get("delta", 0)
    theta = bands.get("theta", 0)

    if alpha < _EEG_ALPHA_MIN:
        _write_log_alert({
            "kind": "EEG_LOW_ALPHA",
            "severity": "warn",
            "module": "vitals.EEG",
            "title": f"脑电图：α 波过低 {alpha:.2f}",
            "body": f"Alpha 波段 {alpha:.2f} < {_EEG_ALPHA_MIN}，提示过度应激/焦虑状态。主导={dominant}。",
            "current_value": alpha,
            "threshold": _EEG_ALPHA_MIN,
        })
    if beta > _EEG_BETA_HIGH:
        _write_log_alert({
            "kind": "EEG_HIGH_BETA",
            "severity": "warn",
            "module": "vitals.EEG",
            "title": f"脑电图：β 波过高 {beta:.2f}",
            "body": f"Beta 波段 {beta:.2f} > {_EEG_BETA_HIGH}，提示认知过度激活。",
            "current_value": beta,
            "threshold": _EEG_BETA_HIGH,
        })
    if delta > _EEG_DELTA_HIGH:
        _write_log_alert({
            "kind": "EEG_HIGH_DELTA",
            "severity": "warn",
            "module": "vitals.EEG",
            "title": f"脑电图：δ 波过高 {delta:.2f}",
            "body": f"Delta 波段 {delta:.2f} > {_EEG_DELTA_HIGH}，可能异常。",
            "current_value": delta,
            "threshold": _EEG_DELTA_HIGH,
        })
    if theta > _EEG_THETA_HIGH:
        _write_log_alert({
            "kind": "EEG_HIGH_THETA",
            "severity": "warn",
            "module": "vitals.EEG",
            "title": f"脑电图：θ 波过高 {theta:.2f}",
            "body": f"Theta 波段 {theta:.2f} > {_EEG_THETA_HIGH}。",
            "current_value": theta,
            "threshold": _EEG_THETA_HIGH,
        })


# ── 超声/炎症检查 ──
def _check_ultrasound(vitals: dict[str, Any]) -> None:
    us = vitals.get("ultrasound") or {}
    hotspots = us.get("hotspots") or []
    inflammation = us.get("inflammation_level", 0)
    alerts_count = us.get("alerts_count", 0)

    if inflammation >= _US_INFLAMMATION_CRITICAL:
        _write_log_alert({
            "kind": "ULTRASOUND_INFLAMMATION_CRITICAL",
            "severity": "critical",
            "module": "vitals.ultrasound",
            "title": f"B超：炎症危重 {inflammation:.2f}",
            "body": f"炎症水平 {inflammation:.2f} ≥ {_US_INFLAMMATION_CRITICAL}，热点={hotspots}",
            "current_value": inflammation,
            "threshold": _US_INFLAMMATION_CRITICAL,
        })
    elif inflammation >= _US_INFLAMMATION_HIGH:
        _write_log_alert({
            "kind": "ULTRASOUND_INFLAMMATION_HIGH",
            "severity": "warn",
            "module": "vitals.ultrasound",
            "title": f"B超：炎症偏高 {inflammation:.2f}",
            "body": f"炎症水平 {inflammation:.2f} ≥ {_US_INFLAMMATION_HIGH}",
            "current_value": inflammation,
            "threshold": _US_INFLAMMATION_HIGH,
        })

    if alerts_count > 0:
        max_hotspot_sev = max((h.get("severity", 0) for h in hotspots), default=0)
        if max_hotspot_sev >= _US_HOTSPOT_SEV_ERROR:
            _write_log_alert({
                "kind": "ULTRASOUND_HOTSPOT_ERROR",
                "severity": "error",
                "module": "vitals.ultrasound",
                "title": f"B超：严重热点（最大 {max_hotspot_sev:.2f}）",
                "body": f"告警数={alerts_count}，热点={hotspots[:3]}",
                "current_value": max_hotspot_sev,
                "threshold": _US_HOTSPOT_SEV_ERROR,
            })
        elif max_hotspot_sev >= _US_HOTSPOT_SEV_WARN:
            _write_log_alert({
                "kind": "ULTRASOUND_HOTSPOT_WARN",
                "severity": "warn",
                "module": "vitals.ultrasound",
                "title": f"B超：热点警告（最大 {max_hotspot_sev:.2f}）",
                "body": f"告警数={alerts_count}，热点={hotspots[:3]}",
                "current_value": max_hotspot_sev,
                "threshold": _US_HOTSPOT_SEV_WARN,
            })


# ── 公开入口 ──
def run_check() -> dict[str, Any]:
    """取 vitals → 阈值检查 → 写告警。返回告警摘要。"""
    vitals = _fetch_vitals_json()
    if not vitals:
        return {"ok": False, "alerts_written": 0, "reason": "vitals_api_unreachable"}

    before = _count_alerts()
    _check_ecg(vitals)
    _check_eeg(vitals)
    _check_ultrasound(vitals)
    after = _count_alerts()
    written = after - before

    return {
        "ok": True,
        "alerts_written": written,
        "vitals_source": vitals.get("ecg", {}).get("data_source", "unknown"),
        "vitals_fresh_sec": vitals.get("freshness", {}).get("stale_seconds", -1),
    }


def _count_alerts() -> int:
    """统计 log_alerts.jsonl 当前行数。"""
    if not LOG_ALERTS_PATH.exists():
        return 0
    try:
        with open(LOG_ALERTS_PATH, "r", encoding="utf-8") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


if __name__ == "__main__":
    result = run_check()
    print(json.dumps(result, ensure_ascii=False, indent=2))
