"""CAD-FL code facts vitals for the kernel orrery service.

The public compatibility surface stays in kernel_orrery_service.py; this
module owns the pure read-only projection implementation.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List


def _load_code_facts_history(path: Path, limit: int = 50) -> List[Dict[str, Any]]:
    """读 code_facts_manifest_history.jsonl tail（按顺序，最近在后）。"""
    try:
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()
        if len(lines) > limit:
            lines = lines[-limit:]
        out: List[Dict[str, Any]] = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out
    except Exception:
        return []


def _compute_code_facts_trend(
    counts: Dict[str, Any],
    built_at: str,
    history: List[Dict[str, Any]],
    target_hours: float = 24.0,
) -> Dict[str, Any]:
    """对比当前 manifest counts vs 历史 basis（≥ target_hours 前最近一条）。

    返回 status ∈ {ok, history_missing, history_too_short}；
    ok 时附 delta_24h（files / symbols / calls / resolved_calls / resolve_ratio /
    orphan_anchors / bindings_kv）。
    """
    if not history:
        return {"status": "history_missing"}
    try:
        cur_dt = datetime.fromisoformat(built_at.replace("Z", "+00:00"))
    except Exception:
        return {"status": "history_missing"}

    basis = None
    basis_dt = None
    for entry in reversed(history):
        at_raw = str(entry.get("at") or "")
        try:
            at_dt = datetime.fromisoformat(at_raw.replace("Z", "+00:00"))
        except Exception:
            continue
        age_h = (cur_dt - at_dt).total_seconds() / 3600
        if age_h >= target_hours:
            basis = entry
            basis_dt = at_dt
            break

    if basis is None:
        oldest_at_raw = None
        for entry in history:
            at_raw = str(entry.get("at") or "")
            try:
                datetime.fromisoformat(at_raw.replace("Z", "+00:00"))
                oldest_at_raw = at_raw
                break
            except Exception:
                continue
        return {
            "status": "history_too_short",
            "history_entries": len(history),
            "oldest_at": oldest_at_raw,
        }

    def _delta(key: str) -> Any:
        a = counts.get(key)
        b = basis.get(key)
        if a is None or b is None:
            return None
        try:
            if isinstance(a, float) or isinstance(b, float):
                return round(float(a) - float(b), 4)
            return int(a) - int(b)
        except Exception:
            return None

    return {
        "status": "ok",
        "basis_at": basis_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "basis_age_hours": round((cur_dt - basis_dt).total_seconds() / 3600, 2),
        "basis_git_head": basis.get("git_head"),
        "history_entries": len(history),
        "delta_24h": {
            "files": _delta("files"),
            "symbols": _delta("symbols"),
            "calls": _delta("calls"),
            "resolved_calls": _delta("resolved_calls"),
            "resolve_ratio": _delta("resolve_ratio"),
            "orphan_anchors": _delta("orphan_anchors"),
            "bindings_kv": _delta("bindings_kv"),
        },
    }


_CODE_FACTS_SIGNAL_DOM_REF = "#mind-full-drawer [data-module=code-facts]"
_CODE_FACTS_SIGNAL_DETAIL_API = "/api/siqqis/code-facts"
_CODE_FACTS_SIGNAL_ORPHAN_24H_WATCH = 50


def _code_facts_signal_pill(snapshot: Dict[str, Any]) -> str:
    """从 snapshot.resolve 压出一串极简 pill（≤16 字）：`解析 NN%·孤儿 MMMM`。"""
    resolve = snapshot.get("resolve") or {}
    parts: List[str] = []
    ratio = resolve.get("resolve_ratio")
    if isinstance(ratio, (int, float)):
        parts.append(f"解析 {ratio * 100:.0f}%")
    orphan = resolve.get("orphan_anchors")
    if isinstance(orphan, int):
        parts.append(f"孤儿 {orphan}")
    return "·".join(parts)


def _code_facts_signal_envelope(tone: str, headline: str, pill: str, reasons: List[str]) -> Dict[str, Any]:
    """统一 signal 封装（ADR-0007.1 §J.3 · routing SSOT §3.8.1 payload 契约）。"""
    return {
        "tone": tone,
        "headline": headline,
        "pill": pill,
        "reasons": list(reasons),
        "reference_to": _CODE_FACTS_SIGNAL_DOM_REF,
        "detail_api": _CODE_FACTS_SIGNAL_DETAIL_API,
    }


def compute_code_facts_signal(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """CAD-FL 聚合徽章（Wave 6 · ADR-0007.1 §J.3 · routing SSOT §3.8.1）。

    把 snapshot 压成一枚 tone 徽章 + headline + pill，给硅炁徽章/北极星引用消费；
    原始 counts/trend 保留在 snapshot 本体，仅在心智监护仪全量抽屉展开时渲染。
    沉默即健康 —— tone=ok 时前端可完全不渲染。

    tone 分级（自上而下，首个命中即返回）：
      alert: status ∈ {missing, schema_mismatch}
      watch: status=stale | warnings 非空 | trend.delta_24h.orphan_anchors 绝对值 > 50
      ok:    以上均未命中
      muted: 未知 status（读盘异常）
    """
    status = str(snapshot.get("status") or "")

    if status == "missing":
        return _code_facts_signal_envelope("alert", "自省缺失", "需要重建", ["status=missing"])
    if status == "schema_mismatch":
        return _code_facts_signal_envelope("alert", "自省失真", "schema 不一致", ["status=schema_mismatch"])
    if status not in {"present", "stale"}:
        return _code_facts_signal_envelope("muted", "自省不确定", "", [f"unknown status={status!r}"])

    pill = _code_facts_signal_pill(snapshot)

    if status == "stale":
        age = snapshot.get("age_hours")
        return _code_facts_signal_envelope("watch", "自省陈旧", pill, [f"status=stale (age_hours={age})"])

    warnings = snapshot.get("warnings") or []
    if warnings:
        return _code_facts_signal_envelope("watch", "自省提醒", pill, [f"warnings={len(warnings)}"])

    trend = snapshot.get("trend") or {}
    if trend.get("status") == "ok":
        delta_24h = trend.get("delta_24h") or {}
        orphan_delta = delta_24h.get("orphan_anchors")
        if isinstance(orphan_delta, (int, float)) and abs(orphan_delta) > _CODE_FACTS_SIGNAL_ORPHAN_24H_WATCH:
            sign = "+" if orphan_delta >= 0 else ""
            return _code_facts_signal_envelope(
                "watch",
                "孤儿锚波动",
                pill,
                [f"orphan_anchors 24h delta={sign}{orphan_delta}"],
            )

    return _code_facts_signal_envelope("ok", "自省稳定", pill, ["status=present", "warnings=0"])


def compute_code_facts_snapshot(
    *,
    data_root: Any,
    project_root: Path,
    read_json: Callable[[Path], Dict[str, Any]],
    load_history: Callable[[Path], List[Dict[str, Any]]] = _load_code_facts_history,
    signal_fn: Callable[[Dict[str, Any]], Dict[str, Any]] = compute_code_facts_signal,
) -> Dict[str, Any]:
    """CAD-FL 体征卡：读 code_facts_manifest.json + 可选 duckdb `meta_schema` + 24h 趋势。

    硅炁只读投影；真相源：ADR-0007.1（manifest + history jsonl）+ ADR-0007.2（duckdb）。
    status ∈ {present, missing, stale, schema_mismatch}，附 warnings 数组。
    若 manifest 与 duckdb schema_version 不一致 → status=schema_mismatch
    并在 warnings 里写明修复命令；超过 48h 未重建 → status=stale。
    trend.status ∈ {ok, history_too_short, history_missing}，ok 时附 24h delta。
    返回顶层嵌 `.signal` 聚合徽章（ADR-0007.1 §J · routing SSOT §3.8）。
    """
    manifest_path = data_root / "code_facts_manifest.json"
    manifest = read_json(manifest_path)

    if not manifest:
        missing_snapshot = {
            "status": "missing",
            "warnings": [
                "code_facts_manifest.json 未找到；" "跑 `python scripts/search/build_all_indexes.py --code-facts` 重建"
            ],
        }
        missing_snapshot["signal"] = signal_fn(missing_snapshot)
        return missing_snapshot

    built_at = str(manifest.get("built_at") or "")
    age_hours = None
    try:
        built_dt = datetime.fromisoformat(built_at.replace("Z", "+00:00"))
        age_hours = (datetime.now(timezone.utc) - built_dt).total_seconds() / 3600
    except Exception:
        pass

    counts = manifest.get("counts") or {}
    warnings: List[str] = []
    status = "present"

    if age_hours is not None and age_hours > 48:
        warnings.append(f"manifest 陈旧 ({age_hours:.1f}h > 48h)；跑 build_all_indexes --code-facts 刷新")
        status = "stale"

    # duckdb 存储策略（ADR-0007.1 §D · build_all_indexes.py 1509-1512 注释）：
    # DuckDB 刻意走**项目本地盘**（NAS+DuckDB 随机写实测 121k rows 卡 5+ 分钟），
    # manifest/json 走 DATA_ROOT（NAS SSOT）。"双位"是架构决策，非异常。
    # 因此体征卡：优先查本地，再查 DATA_ROOT 兜底（以防未来策略变更或开发机覆写）。
    duckdb_schema = None
    duckdb_exists = False
    duckdb_location = None
    duckdb_local = project_root / "data" / "code_facts.duckdb"
    duckdb_nas = Path(str(data_root / "code_facts.duckdb"))
    duckdb_actual = None
    if duckdb_local.exists():
        duckdb_actual = duckdb_local
        duckdb_location = "project_local"
    elif duckdb_nas.exists():
        duckdb_actual = duckdb_nas
        duckdb_location = "data_root"
    else:
        warnings.append(
            "duckdb 未构建：项目本地与 DATA_ROOT 下均缺失；"
            "跑 `python scripts/search/build_all_indexes.py --code-facts --code-facts-duckdb` 重建"
        )

    if duckdb_actual is not None:
        duckdb_exists = True
        try:
            import duckdb as _duckdb

            con = _duckdb.connect(str(duckdb_actual), read_only=True)
            try:
                row = con.execute("SELECT value FROM meta_schema WHERE key='schema_version' LIMIT 1").fetchone()
                if row:
                    duckdb_schema = str(row[0])
            finally:
                con.close()
        except Exception:
            pass

    manifest_schema = manifest.get("schema_version")
    if duckdb_schema and manifest_schema and duckdb_schema != manifest_schema:
        warnings.append(
            f"schema 不一致：manifest={manifest_schema} vs duckdb={duckdb_schema}；"
            "建议跑 build_all_indexes --code-facts --code-facts-duckdb 同步重建"
        )
        status = "schema_mismatch"

    history_path = data_root / "code_facts_manifest_history.jsonl"
    history = load_history(Path(str(history_path)))
    trend = _compute_code_facts_trend(counts, built_at, history)

    snapshot: Dict[str, Any] = {
        "status": status,
        "schema": {
            "manifest": manifest_schema,
            "duckdb": duckdb_schema,
            "coherent": (duckdb_schema is None) or (duckdb_schema == manifest_schema),
        },
        "built_at": built_at,
        "age_hours": round(age_hours, 2) if age_hours is not None else None,
        "extractor_version": manifest.get("extractor_version"),
        "git_head": str(manifest.get("git_head") or "")[:12],
        "counts": {
            "files": counts.get("files"),
            "symbols": counts.get("symbols"),
            "calls": counts.get("calls"),
            "imports": counts.get("imports"),
            "decorates": counts.get("decorates"),
        },
        "resolve": {
            "resolved_calls": counts.get("resolved_calls"),
            "resolve_ratio": counts.get("resolve_ratio"),
            "orphan_anchors": counts.get("orphan_anchors"),
            "bindings_kv": counts.get("bindings_kv"),
        },
        "duckdb": {
            "exists": duckdb_exists,
            "schema_version": duckdb_schema,
            "location": duckdb_location,
            "location_expected": "project_local",
            "location_note": (
                "DuckDB 刻意走项目本地（ADR-0007.1 §D · build_all_indexes.py 1509-1512）；"
                "NAS+DuckDB 随机写实测会卡 5+ 分钟。manifest 走 DATA_ROOT/NAS 是正常双根。"
            ),
        },
        "duration_sec": manifest.get("duration_sec"),
        "perf_violation": manifest.get("perf_violation"),
        "trend": trend,
        "warnings": warnings,
    }
    snapshot["signal"] = signal_fn(snapshot)
    return snapshot


__all__ = [
    "_compute_code_facts_trend",
    "_load_code_facts_history",
    "compute_code_facts_signal",
    "compute_code_facts_snapshot",
]
