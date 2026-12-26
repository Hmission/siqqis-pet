"""
SIQQIS_CORE 远端模型调用监控：只读聚合 `data/model_usage_unified.jsonl` 尾部窗口。

分组：`sub_brain`（副脑）· `cerebellum`（小脑）· `legacy_122b` / `legacy_qwennext_80b`（已退休舰队历史窗口）· other_llm
SSOT：现役型号与卡 id 仅取自 `config/sub_brain.py`，本文件禁再硬编码模型名。
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import urlparse

# 现役双脑舰队的分桶依据一律取自 `config/sub_brain.py`（它自称「禁止散落硬编码模型名」）。
# 2026-09-06 评分体检（ADR-0376 L13）：本文件曾按**已退休**实体名（122B / 9701 frob-qwen3-coder-next）
# 分两个主桶，而双脑已于 09-04 归位 qwen3.8-max/flash → 两个主桶永远为 0，控制台
# 「122B 暂无窗口样本」看起来像没流量、其实是口径停在退休型号上（同 L11）。
# 现主桶按角色命名，旧舰队降为 legacy_* 历史组（有真样本才显示，不假装还在跑）。
GROUP_SUB_BRAIN = "sub_brain"
GROUP_CEREBELLUM = "cerebellum"
GROUP_LEGACY_122B = "legacy_122b"
GROUP_LEGACY_QWENNEXT = "legacy_qwennext_80b"
MONITOR_GROUPS = (GROUP_SUB_BRAIN, GROUP_CEREBELLUM, GROUP_LEGACY_122B, GROUP_LEGACY_QWENNEXT)

try:
    from config.sub_brain import (
        CEREBELLUM_CONFIG_ID,
        CEREBELLUM_MODEL,
        SUB_BRAIN_CONFIG_ID,
        SUB_BRAIN_MODEL,
    )
except Exception:  # 配置不可用 → 置空，调用一律落 other_llm（绝不拿旧型号名猜现役）
    SUB_BRAIN_CONFIG_ID = CEREBELLUM_CONFIG_ID = ""
    SUB_BRAIN_MODEL = CEREBELLUM_MODEL = ""

# ── 以下为已退休舰队的历史指纹（只用于归入 legacy_* 组）──
# 与 seed / 用户手建卡可能 id 对齐（见 model_routing_table / api 配置中心）
CONFIG_SUBBRAIN_122B = frozenset({"qwen235b_122b_gptq_int4"})
CONFIG_QWENNEXT_80B = frozenset(
    {
        "qwen235b_1777314480908",  # API 配置中心真实 id；旧别名 qwen235b_awq 已废弃（ADR-0071）
    }
)

HOST_122B = "zensign.clcn.net.cn"
HOST_QWENNEXT = "39.96.187.73"
PORT_QWENNEXT = "9701"

MODEL_122B_SUBSTR = "qwen3.5-122b-a10b-gptq-int4"


def _low(s: Any) -> str:
    return str(s or "").strip().lower()


def _entry_timestamp(entry: dict) -> datetime | None:
    raw = str(entry.get("ts") or entry.get("timestamp") or "").strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _entry_date_local(entry: dict) -> date | None:
    ts = _entry_timestamp(entry)
    if not ts:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).date()


def _endpoint_str(entry: dict) -> str:
    return str(entry.get("runtime_endpoint") or entry.get("endpoint") or "")


def classify_monitor_group(entry: dict) -> str:
    """将单条用量日志归入监控分组：现役副脑 / 现役小脑 / 已退休舰队 / 其它。

    先现役后退休：现役命中靠 SSOT 卡 id 或模型名全等（不拿子串猜），避开旧型号名
    包含关系带来的误归组；任何未命中的都不编入现役（宁可落 other_llm）。
    """
    cfg = str(entry.get("config_id") or "").strip()
    model = _low(entry.get("model"))

    if SUB_BRAIN_MODEL and (cfg == SUB_BRAIN_CONFIG_ID or model == _low(SUB_BRAIN_MODEL)):
        return GROUP_SUB_BRAIN
    if CEREBELLUM_MODEL and (cfg == CEREBELLUM_CONFIG_ID or model == _low(CEREBELLUM_MODEL)):
        return GROUP_CEREBELLUM

    if cfg in CONFIG_SUBBRAIN_122B:
        return GROUP_LEGACY_122B
    if cfg in CONFIG_QWENNEXT_80B:
        return GROUP_LEGACY_QWENNEXT

    ep = _endpoint_str(entry)
    low_ep = ep.lower()
    # 公网 9701 入口优先于模型名字段（避免串配置时误归组）
    if HOST_QWENNEXT in low_ep and f":{PORT_QWENNEXT}" in low_ep:
        return GROUP_LEGACY_QWENNEXT
    if HOST_122B in low_ep:
        return GROUP_LEGACY_122B

    if "qwen3-coder-next" in model or "frob/" in model:
        return GROUP_LEGACY_QWENNEXT
    if MODEL_122B_SUBSTR in model or ("122b" in model and "gptq" in model):
        return GROUP_LEGACY_122B
    if "122b" in model and "coder-next" not in model and "qwen3.5" in model:
        return GROUP_LEGACY_122B

    return "other_llm"


def _is_failed(entry: dict) -> bool:
    status = _low(entry.get("status"))
    if entry.get("success") is False:
        return True
    if status in {"error", "failed", "timeout"}:
        return True
    if str(entry.get("error") or "").strip():
        return True
    return False


def _is_client_timeout_without_error(entry: dict) -> bool:
    return (
        _is_failed(entry)
        and not str(entry.get("error") or "").strip()
        and float(entry.get("latency_ms") or 0) >= 170000
    )


def _failure_kind(entry: dict) -> str:
    if not _is_failed(entry):
        return ""
    error = str(entry.get("error") or "")
    low = error.lower()
    if _is_client_timeout_without_error(entry):
        return "client_timeout_or_empty_response"
    if "all connection attempts failed" in low or "connect" in low or "connection" in low:
        return "connection"
    if "401" in error or "api key" in low or "authentication" in low:
        return "credentials"
    if "timeout" in low or "timed out" in low:
        return "timeout"
    if error:
        return "remote_or_runtime_error"
    return "unknown_failure"


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    xs = sorted(float(x) for x in values if x and x > 0)
    if not xs:
        return 0.0
    k = max(0, min(len(xs) - 1, int(math.ceil(0.95 * len(xs)) - 1)))
    return round(xs[k], 1)


def _error_label_zh(error: str) -> str:
    e = (error or "").strip()
    low = e.lower()
    if not e:
        return ""
    if "404" in e or "not found" in low:
        return "远端 404"
    if "timeout" in low or "timed out" in low:
        return "超时"
    if "connection" in low or "connect" in low or "refused" in low:
        return "连接失败"
    if "model" in low and ("not found" in low or "invalid" in low or "mismatch" in low):
        return "模型名不匹配"
    return e[:120]


def _entry_error_label_zh(entry: dict) -> str:
    if _is_client_timeout_without_error(entry):
        return "本地等待超时/无内容返回（远端可能仍完成）"
    return _error_label_zh(str(entry.get("error") or ""))


def _safe_host_path(endpoint: str) -> str:
    if not (endpoint or "").strip():
        return "—"
    s = endpoint.strip()
    if s.startswith("http://") or s.startswith("https://"):
        try:
            u = urlparse(s)
            path = u.path or ""
            if not path or path == "/":
                return f"{u.hostname or ''}:{u.port or ''}".rstrip(":")
            return f"{u.hostname or ''}{path}"
        except Exception:
            return s[:80]
    return s[:120]


def build_model_call_monitor_payload(
    entries: list[dict],
    *,
    today_utc: date | None = None,
    recent_limit: int = 20,
    errors_only: bool = False,
    source_filter: str = "",
) -> dict[str, Any]:
    """由已 tail 的 JSONL 条目构建监控载荷。"""
    today_utc = today_utc or datetime.now(timezone.utc).date()
    sf = (source_filter or "").strip().lower()

    groups_meta = {
        GROUP_SUB_BRAIN: {
            "id": GROUP_SUB_BRAIN,
            "title": f"副脑 {SUB_BRAIN_MODEL or '（配置未取到）'}",
            "hint": "config/sub_brain.py · 百炼 DashScope（2026-09-04 大王定调归位）",
        },
        GROUP_CEREBELLUM: {
            "id": GROUP_CEREBELLUM,
            "title": f"小脑 {CEREBELLUM_MODEL or '（配置未取到）'}",
            "hint": "config/sub_brain.py · 高频卸载/本地层承接",
        },
        GROUP_LEGACY_122B: {
            "id": GROUP_LEGACY_122B,
            "title": "已退休 · 122B 副脑",
            "hint": "zensign / Qwen3.5-122B-A10B-GPTQ-Int4（历史窗口保留展示，现役不归此组）",
        },
        GROUP_LEGACY_QWENNEXT: {
            "id": GROUP_LEGACY_QWENNEXT,
            "title": "已退休 · Qwen3-Coder-Next 80B",
            "hint": "9701 / frob/qwen3-coder-next（历史窗口保留展示，现役不归此组）",
        },
    }

    by_group: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        g = classify_monitor_group(e)
        by_group[g].append(e)

    source_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    def summarize_group(gid: str) -> dict[str, Any]:
        rows = by_group.get(gid, [])
        latencies: list[float] = []
        today_n = 0
        ok_n = 0
        last_ts: str | None = None
        last_err: str = ""
        for e in rows:
            d = _entry_date_local(e)
            if d == today_utc:
                today_n += 1
            if not _is_failed(e):
                ok_n += 1
            lm = float(e.get("latency_ms") or 0)
            if lm > 0:
                latencies.append(lm)
            ts = str(e.get("ts") or e.get("timestamp") or "")
            if ts and (last_ts is None or ts > last_ts):
                last_ts = ts
        total = len(rows)
        fail_n = total - ok_n
        failure_kinds: dict[str, int] = defaultdict(int)
        for e in rows:
            kind = _failure_kind(e)
            if kind:
                failure_kinds[kind] += 1
        client_timeout_n = failure_kinds.get("client_timeout_or_empty_response", 0)
        remote_error_n = fail_n - client_timeout_n
        dominant_failure_kind = ""
        if failure_kinds:
            dominant_failure_kind = sorted(failure_kinds.items(), key=lambda item: (-item[1], item[0]))[0][0]
        for e in rows:
            src = str(e.get("source") or "unknown")
            tt = str(e.get("task_type") or e.get("route") or "—")
            key = f"{src} · {tt}"
            source_counts[gid][key] += 1

        return {
            "group_id": gid,
            "title": groups_meta.get(gid, {}).get("title", gid),
            "hint": groups_meta.get(gid, {}).get("hint", ""),
            "calls_total_window": total,
            "calls_today": today_n,
            "success_count": ok_n,
            "failure_count": fail_n,
            "success_rate_pct": round(100.0 * ok_n / total, 1) if total else 0.0,
            "completion_rate_pct": round(100.0 * ok_n / total, 1) if total else 0.0,
            "remote_success_rate_pct": round(100.0 * (total - remote_error_n) / total, 1) if total else 0.0,
            "local_timeout_rate_pct": round(100.0 * client_timeout_n / total, 1) if total else 0.0,
            "client_timeout_count": client_timeout_n,
            "remote_error_count": remote_error_n,
            "failure_kind_counts": dict(failure_kinds),
            "dominant_failure_kind": dominant_failure_kind,
            "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else 0.0,
            "p95_latency_ms": _p95(latencies),
            "last_call_ts": last_ts,
            "last_error": last_err,
        }

    # 最近错误（每组）
    last_errors: dict[str, str] = {}
    for gid in MONITOR_GROUPS:
        for e in reversed(by_group.get(gid, [])):
            if _is_failed(e):
                last_errors[gid] = _entry_error_label_zh(e)[:200]
                break
    group_sums: dict[str, dict[str, Any]] = {}
    for gid in MONITOR_GROUPS:
        _gs = summarize_group(gid)
        _gs["last_error"] = last_errors.get(gid, "")
        _gs["retired"] = gid.startswith("legacy_")
        group_sums[gid] = _gs

    # recent calls（安全字段）
    recent_src: list[dict] = []
    for e in reversed(entries):
        if errors_only and not _is_failed(e):
            continue
        if sf:
            if sf not in _low(e.get("source")):
                continue
        g = classify_monitor_group(e)
        ep = _endpoint_str(e)
        recent_src.append(
            {
                "ts": str(e.get("ts") or e.get("timestamp") or ""),
                "source": str(e.get("source") or ""),
                "task_type": str(e.get("task_type") or ""),
                "route": str(e.get("route") or ""),
                "group": g,
                "model": str(e.get("model") or ""),
                "config_id": str(e.get("config_id") or ""),
                "endpoint_display": _safe_host_path(ep),
                "latency_ms": int(e.get("latency_ms") or 0),
                "prompt_tokens": int(e.get("prompt_tokens") or 0),
                "prompt_chars": int(e.get("prompt_chars") or 0),
                "system_prompt_chars": int(e.get("system_prompt_chars") or 0),
                "tokens": int(e.get("tokens") or e.get("total_tokens") or 0),
                "ok": not _is_failed(e),
                "status": str(e.get("status") or ""),
                "error_raw": (str(e.get("error") or "")[:200]),
                "error_kind": _failure_kind(e),
                "client_timeout": _is_client_timeout_without_error(e),
                "error_label_zh": _entry_error_label_zh(e),
                "trace_id": str(e.get("trace_id") or e.get("DWS_TRACE_ID") or ""),
                "session_id": str(e.get("session_id") or e.get("DWS_SESSION") or ""),
            }
        )
        if len(recent_src) >= recent_limit:
            break
    # 保持「最新在上」：reversed(iter) 已先收集最新

    # 来源分布（各组分别统计）
    distribution: list[dict[str, Any]] = []
    for gid in MONITOR_GROUPS:
        for key, n in sorted(source_counts[gid].items(), key=lambda x: -x[1])[:12]:
            distribution.append({"group": gid, "key": key, "count": n})

    return {
        "summary": {
            **group_sums,
            "other_llm_window_total": len(by_group.get("other_llm", [])),
        },
        "groups": dict(group_sums),
        "fleet_ssot": "config/sub_brain.py（副脑/小脑型号与卡 id 单一真源）",
        "source_distribution": distribution,
        "recent_calls": recent_src,
        "window_size": len(entries),
        "today_utc": today_utc.isoformat(),
    }
