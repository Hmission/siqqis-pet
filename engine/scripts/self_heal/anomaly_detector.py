#!/usr/bin/env python3
"""
anomaly_detector.py — SIQQIS_CORE 生命体征统计异常检测

基于 /api/siqqis/vitals 返回的体征数据，使用 z-score + 规则判定
检测统计异常。零外部依赖，仅用 Python stdlib。

用法:
  python scripts/self_heal/anomaly_detector.py --dry-run       # 只读分析
  python scripts/self_heal/anomaly_detector.py --check         # 检测 + 更新基线
  python scripts/self_heal/anomaly_detector.py --init-baseline # 从历史初始化基线

版本: v1.0.0 | 2026-05-13 | 14专工工具链开源落地 C2
专工: 灵芝（self-heal-medic）
"""

import json
import math
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# ── 配置 ──────────────────────────────────────────────────
VITALS_URL = os.environ.get("SIQQIS_VITALS_URL", "http://127.0.0.1:8888/api/siqqis/vitals")  # 2026-09-21：默认 8001（未部署）死路 → 母仓规范 8888
BASELINE_FILE = Path("data/self_heal/anomaly_baseline.json")
OUTPUT_DIR = Path("data/self_heal")

# z-score 阈值
Z_THRESHOLD = 2.5  # 一般异常
Z_THRESHOLD_FRESH = 2.0  # 新鲜度异常（更敏感）


def fetch_vitals():
    """从 /vitals API 获取当前体征数据"""
    try:
        with urllib.request.urlopen(VITALS_URL, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        return {"_error": str(e), "_unreachable": True}


def load_baseline():
    """加载历史基线"""
    if BASELINE_FILE.exists():
        with open(BASELINE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"sample_size": 0, "window": "24h", "means": {}, "stds": {}, "updated_at": None}


def save_baseline(baseline):
    """持久化基线"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    baseline["updated_at"] = datetime.now(timezone.utc).isoformat()
    with open(BASELINE_FILE, "w", encoding="utf-8") as f:
        json.dump(baseline, f, indent=2, ensure_ascii=False)


def z_score(value, mean, std):
    """计算 z-score，std=0 时返回 0（无变异性）"""
    if std == 0:
        return 0.0
    return (value - mean) / std


def severity_label(abs_z):
    """根据 z-score 绝对值返回严重度标签"""
    if abs_z >= 4.0:
        return "critical"
    if abs_z >= 3.0:
        return "high"
    if abs_z >= Z_THRESHOLD:
        return "medium"
    return "low"


def detect_numeric_anomalies(current, baseline):
    """对数值字段做 z-score 异常检测"""
    anomalies = []
    numeric_fields = {
        ("ecg", "bpm"): ("ECG BPM", "55-90"),
        ("ultrasound", "inflammation_level"): ("Ultrasound 炎症水平", "0-1"),
        ("freshness", "max_source_age_sec"): ("新鲜度 max_age", "<300"),
    }

    for (parent, field), (label, normal_range) in numeric_fields.items():
        key = f"{parent}.{field}"
        value = _dig(current, [parent, field])
        if value is None:
            continue

        mean = baseline.get("means", {}).get(key)
        std = baseline.get("stds", {}).get(key)
        if mean is None or std is None:
            continue

        z = z_score(value, mean, std)
        threshold = Z_THRESHOLD_FRESH if "freshness" in key else Z_THRESHOLD
        if abs(z) > threshold:
            anomalies.append(
                {
                    "field": key,
                    "current_value": value,
                    "mean": round(mean, 2),
                    "std": round(std, 2),
                    "z_score": round(z, 2),
                    "severity": severity_label(abs(z)),
                    "message": f"{label} 异常：{value}（偏离均值{z:+.1f}σ，正常范围{normal_range}）",
                }
            )

    return anomalies


def detect_rule_anomalies(current):
    """规则判定离散/枚举异常"""
    rules = [
        {
            "condition": lambda c: _dig(c, ["ecg", "data_source"]) in ("synthetic", "error"),
            "field": "ecg.data_source",
            "severity": "high",
            "message": lambda c: f"ECG 数据源异常: {_dig(c, ['ecg', 'data_source'])}",
        },
        {
            "condition": lambda c: _dig(c, ["ecg", "rhythm"]) == "arrhythmia",
            "field": "ecg.rhythm",
            "severity": "critical",
            "message": lambda c: f"ECG 心律失常: recent_error_hits={_dig(c, ['ecg', 'recent_error_hits'])}",
        },
        {
            "condition": lambda c: _dig(c, ["ecg", "freshness_tier"]) in ("dead", "very_dead"),
            "field": "ecg.freshness_tier",
            "severity": "high",
            "message": lambda c: f"ECG 数据陈旧: {_dig(c, ['ecg', 'freshness_tier'])}",
        },
        {
            "condition": lambda c: _dig(c, ["ultrasound", "dead_writers_count"], 0) > 0,
            "field": "ultrasound.dead_writers_count",
            "severity": "critical",
            "message": lambda c: f"死亡 Writer 进程数: {_dig(c, ['ultrasound', 'dead_writers_count'])} — 立即检查 daemon",
        },
        {
            "condition": lambda c: _dig(c, ["ultrasound", "data_source"]) in ("synthetic", "error"),
            "field": "ultrasound.data_source",
            "severity": "high",
            "message": lambda c: f"Ultrasound 数据源异常: {_dig(c, ['ultrasound', 'data_source'])}",
        },
        {
            "condition": lambda c: _dig(c, ["freshness", "freshness_tier"]) in ("dead", "very_dead"),
            "field": "freshness.freshness_tier",
            "severity": "high",
            "message": lambda c: f"全局数据陈旧: {_dig(c, ['freshness', 'freshness_tier'])}",
        },
        {
            "condition": lambda c: _dig(c, ["contract_version"]) != "1.0",
            "field": "contract_version",
            "severity": "medium",
            "message": lambda c: f"契约版本变更: {_dig(c, ['contract_version'])}（期望 1.0）",
        },
        {
            "condition": lambda c: _dig(c, ["eeg", "data_source"]) in ("synthetic", "error"),
            "field": "eeg.data_source",
            "severity": "medium",
            "message": lambda c: f"EEG 数据源异常: {_dig(c, ['eeg', 'data_source'])}",
        },
    ]

    anomalies = []
    for rule in rules:
        try:
            if rule["condition"](current):
                anomalies.append(
                    {
                        "field": rule["field"],
                        "current_value": _dig(current, rule["field"].split(".")),
                        "severity": rule["severity"],
                        "message": rule["message"](current),
                    }
                )
        except Exception:
            pass

    return anomalies


def compute_score(current, anomalies):
    """综合评分 0-100"""
    score = 100

    # 每条异常扣分
    severity_deduct = {"low": 3, "medium": 8, "high": 15, "critical": 25}
    for a in anomalies:
        score -= severity_deduct.get(a.get("severity", "medium"), 8)

    # data_source=synthetic 额外扣分
    if _dig(current, ["ecg", "data_source"]) == "synthetic":
        score -= 10
    if _dig(current, ["eeg", "data_source"]) == "synthetic":
        score -= 10
    if _dig(current, ["ultrasound", "data_source"]) == "synthetic":
        score -= 10

    return max(0, min(100, score))


def _dig(obj, keys, default=None):
    """安全深值读取"""
    for k in keys:
        if isinstance(obj, dict):
            obj = obj.get(k)
        else:
            return default
        if obj is None:
            return default
    return obj


def _update_baseline_means(baseline, current):
    """增量更新基线均值和标准差（Welford 算法）"""
    numeric_fields = [
        ("ecg", "bpm"),
        ("ultrasound", "inflammation_level"),
        ("freshness", "max_source_age_sec"),
    ]

    for parent, field in numeric_fields:
        key = f"{parent}.{field}"
        value = _dig(current, [parent, field])
        if value is None:
            continue

        n = baseline.get("sample_size", 0) + 1
        old_mean = baseline.get("means", {}).get(key, 0.0)
        old_var = baseline.get("stds", {}).get(key, 0.0) ** 2

        # 简单的移动平均更新（非严格 Welford，但足够）
        new_mean = old_mean + (value - old_mean) / n
        new_var = old_var + ((value - old_mean) * (value - new_mean) - old_var) / n
        new_std = math.sqrt(max(0, new_var))

        baseline.setdefault("means", {})[key] = round(new_mean, 4)
        baseline.setdefault("stds", {})[key] = round(new_std, 4)

    baseline["sample_size"] = baseline.get("sample_size", 0) + 1


def generate_report(current, anomalies, baseline, is_dry_run):
    """生成结构化报告"""
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "analyzer_version": "1.0.0",
        "mode": "dry_run" if is_dry_run else "check",
        "baseline": {
            "sample_size": baseline.get("sample_size", 0),
            "window": baseline.get("window", "24h"),
            "last_updated": baseline.get("updated_at"),
        },
        "current": _sanitize_current(current),
        "anomalies": anomalies,
        "anomaly_count": len(anomalies),
        "score": {
            "overall": compute_score(current, anomalies),
            "breakdown": _score_breakdown(current),
        },
        "recommendation": _generate_recommendation(anomalies),
    }


def _sanitize_current(current):
    """只保留关键字段，避免臃肿"""
    return {
        "ecg": {
            k: current.get("ecg", {}).get(k)
            for k in ["bpm", "rhythm", "data_source", "freshness_tier", "recent_error_hits"]
            if k in current.get("ecg", {})
        },
        "eeg": {
            k: current.get("eeg", {}).get(k) for k in ["dominant", "mode", "data_source"] if k in current.get("eeg", {})
        },
        "ultrasound": {
            k: current.get("ultrasound", {}).get(k)
            for k in ["alerts_count", "inflammation_level", "dead_writers_count", "data_source"]
            if k in current.get("ultrasound", {})
        },
        "freshness": current.get("freshness", {}),
        "contract_version": current.get("contract_version"),
    }


def _score_breakdown(current):
    """分路评分"""
    ecg_score = 100
    if _dig(current, ["ecg", "data_source"]) in ("synthetic", "error"):
        ecg_score -= 30
    if _dig(current, ["ecg", "rhythm"]) == "arrhythmia":
        ecg_score -= 25
    if _dig(current, ["ecg", "freshness_tier"]) in ("dead", "very_dead"):
        ecg_score -= 25

    eeg_score = 100
    if _dig(current, ["eeg", "data_source"]) in ("synthetic", "error"):
        eeg_score -= 30

    ultrasound_score = 100
    if _dig(current, ["ultrasound", "dead_writers_count"], 0) > 0:
        ultrasound_score -= 50
    if _dig(current, ["ultrasound", "data_source"]) in ("synthetic", "error"):
        ultrasound_score -= 30

    freshness_score = 100
    tier = _dig(current, ["freshness", "freshness_tier"])
    if tier == "very_dead":
        freshness_score -= 50
    elif tier == "dead":
        freshness_score -= 30
    elif tier == "stale":
        freshness_score -= 15

    return {
        "ecg": max(0, ecg_score),
        "eeg": max(0, eeg_score),
        "ultrasound": max(0, ultrasound_score),
        "freshness": max(0, freshness_score),
    }


def _generate_recommendation(anomalies):
    """基于异常模式生成建议"""
    critical_fields = [a["field"] for a in anomalies if a.get("severity") == "critical"]

    if "ultrasound.dead_writers_count" in critical_fields:
        return "立即检查 guardian daemon 是否运行，可能有 writer 进程死亡"

    if any("freshness" in a["field"] for a in anomalies):
        return "数据采集管道可能断裂，建议检查数据源文件是否存在"

    if any("data_source" in a["field"] for a in anomalies):
        return "至少一条体征通道降级为 synthetic，建议检查对应 writer/guardian"

    if anomalies:
        return f"发现 {len(anomalies)} 条异常，建议详细分析并做自愈评估"

    return "所有体征正常，无异常发现"


def init_baseline():
    """从历史 vitals 数据初始化基线（使用默认值占位）"""
    baseline = {
        "sample_size": 0,
        "window": "24h",
        "means": {
            "ecg.bpm": 60.0,
            "ultrasound.inflammation_level": 0.2,
            "freshness.max_source_age_sec": 150.0,
        },
        "stds": {
            "ecg.bpm": 15.0,
            "ultrasound.inflammation_level": 0.15,
            "freshness.max_source_age_sec": 100.0,
        },
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    save_baseline(baseline)
    print(json.dumps({"status": "baseline_initialized", "baseline": baseline}, ensure_ascii=False))


def run(mode="dry_run"):
    """主入口"""
    is_dry_run = mode == "dry_run"

    # 1. 获取当前体征
    current = fetch_vitals()
    if current.get("_unreachable"):
        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "analyzer_version": "1.0.0",
            "mode": mode,
            "error": "vitals_unreachable",
            "detail": current.get("_error"),
            "anomalies": [],
            "score": {"overall": 0},
        }
        print(json.dumps(report, ensure_ascii=False))
        return

    # 2. 加载基线
    baseline = load_baseline()

    # 3. 检测异常
    numeric_anomalies = detect_numeric_anomalies(current, baseline)
    rule_anomalies = detect_rule_anomalies(current)
    all_anomalies = numeric_anomalies + rule_anomalies

    # 4. 更新基线（仅在 --check 模式）
    if not is_dry_run and all(not a.get("field", "").startswith("ultrasound.dead_writers") for a in all_anomalies):
        _update_baseline_means(baseline, current)
        save_baseline(baseline)

    # 5. 生成报告
    report = generate_report(current, all_anomalies, baseline, is_dry_run)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if "--init-baseline" in sys.argv:
        init_baseline()
    elif "--check" in sys.argv:
        run(mode="check")
    else:
        run(mode="dry_run")
