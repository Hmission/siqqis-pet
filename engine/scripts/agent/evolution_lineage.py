"""SIQQIS_CORE-EVO-1: 演化谱系追踪。
管理 data/king_evolution/lineage.jsonl —— 记录每次进化建议的完整生命周期：
  建议生成 → 接受/拒绝 → 应用 → 效果评估

用法：
  python scripts/agent/evolution_lineage.py --lineage              # 显示演化时间线
  python scripts/agent/evolution_lineage.py --record '{"metrics_snapshot": {...}}'  # 记录新建议
  python scripts/agent/evolution_lineage.py --accept <id>          # 接受建议
  python scripts/agent/evolution_lineage.py --reject <id>          # 拒绝建议
  python scripts/agent/evolution_lineage.py --apply <id>           # 标记已应用
  python scripts/agent/evolution_lineage.py --evaluate <id> '{"metrics_after": {...}}'  # 记录效果
  python scripts/agent/evolution_lineage.py --stats                # 统计摘要
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent.parent

try:
    if str(BASE_DIR) not in sys.path:
        sys.path.insert(0, str(BASE_DIR))
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root as _gdr
    from utils.storage_roots import get_king_evolution_root as _gker

    _DATA_ROOT = _gdr()
    _KING_ROOT = _gker()
except Exception:
    _DATA_ROOT = BASE_DIR / "data"
    _KING_ROOT = BASE_DIR / "data" / "king_evolution"

# 2026-09-17 根位修正：lineage 属 king_evolution 域 → 按 ADR-0380 真身=热根，
# 与 daemon.KING_DIR / 其余读者（evolution_main_loop、hooks、governance_packet 均 import
# 本模块常量）同根。旧实现走 get_data_root()（冷根）→ 实账户在冷根、读者按政策看热根，
# 同账本两地址。冷根 21 条存量已在本波迁移入热根，冷副本改名 *.migrated_20260917 存档。
LINEAGE_FILE = _KING_ROOT / "lineage.jsonl"
SPOT_CHECK_TRACES_PATH = _DATA_ROOT / "governance" / "spot_check_traces.jsonl"
INGESTED_SPOT_TRACE_IDS = _KING_ROOT / "ingested_spot_check_trace_ids.json"
# 本模块自写自读的三个 king_evolution 域标记（lineage / ingested_ids / ingested_starmap）→ 统一热根
INGESTED_STARMAP_DIGEST = _KING_ROOT / "ingested_starmap_alignment_digest.json"

# 并发写保护 · sidecar 文件锁(msvcrt/fcntl) · 见 _lineage_lock.py
try:
    from scripts.agent._lineage_lock import exclusive_lock, LineageLockTimeout  # noqa: E402
except Exception:  # pragma: no cover - 同目录 fallback(直接当脚本跑时)
    _here = Path(__file__).resolve().parent
    if str(_here) not in sys.path:
        sys.path.insert(0, str(_here))
    from _lineage_lock import exclusive_lock, LineageLockTimeout  # type: ignore[no-redef]


def _ensure_dir() -> None:
    """确保 lineage 文件目录存在。"""
    LINEAGE_FILE.parent.mkdir(parents=True, exist_ok=True)


def _read_all() -> list[dict]:
    """读取所有 lineage 条目。"""
    if not LINEAGE_FILE.exists():
        return []
    entries = []
    with open(LINEAGE_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return entries


def _write_all(entries: list[dict]) -> None:
    """重写所有条目（用于更新操作）。

    受 sidecar 文件锁保护 · 与并发 _append 互斥 · 避免:
      - 正在 append 时被 truncate => 数据丢失
      - 多个 writer 同时 overwrite => 最后写赢但中间态错乱
    """
    _ensure_dir()
    payload = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries)
    data = payload.encode("utf-8")
    with exclusive_lock(LINEAGE_FILE):
        with open(LINEAGE_FILE, "wb") as f:
            f.write(data)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass


def _append(entry: dict) -> None:
    """追加一条记录 · OS 级排他锁 + 整行 bytes 一次 write + fsync。

    并发安全保证:
      1. 持锁期间其他 writer 阻塞(最多 3 秒 · 超时抛 LineageLockTimeout)
      2. 整条 record 组装成单个 bytes · f.write(data) 一次系统调用 ·
         避免多次 write 被穿插(即使没锁也能保原子性于 POSIX 4K 之内)
      3. flush + fsync · 崩溃前落盘
    """
    _ensure_dir()
    record_line = json.dumps(entry, ensure_ascii=False) + "\n"
    data = record_line.encode("utf-8")
    with exclusive_lock(LINEAGE_FILE):
        with open(LINEAGE_FILE, "ab") as f:
            f.write(data)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass


def restore_bytes(raw: bytes) -> None:
    """灾备恢复：整文件覆盖写 lineage（sidecar 排他锁 + 单次 bytes 写入 + fsync）。

    供 ``scripts/survival/restore_lineage.py overwrite`` 走 canonical 写口，
    避免恢复工具在 canonical 模块之外再开裸写路径。
    """
    _ensure_dir()
    with exclusive_lock(LINEAGE_FILE):
        with open(LINEAGE_FILE, "wb") as f:
            f.write(raw)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass


def _find_by_id(entries: list[dict], suggestion_id: str) -> tuple[int, dict | None]:
    """按 ID 查找条目。支持前缀匹配。"""
    for i, entry in enumerate(entries):
        eid = entry.get("suggestion_id", "")
        if eid == suggestion_id or eid.startswith(suggestion_id):
            return i, entry
    return -1, None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_ingested_spot_ids() -> set[str]:
    if not INGESTED_SPOT_TRACE_IDS.exists():
        return set()
    try:
        data = json.loads(INGESTED_SPOT_TRACE_IDS.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return set(str(x) for x in data)
        if isinstance(data, dict) and "ids" in data:
            return set(str(x) for x in data["ids"])
    except (json.JSONDecodeError, OSError):
        pass
    return set()


def _save_ingested_spot_ids(ids: set[str]) -> None:
    INGESTED_SPOT_TRACE_IDS.parent.mkdir(parents=True, exist_ok=True)
    INGESTED_SPOT_TRACE_IDS.write_text(
        json.dumps(sorted(ids), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def ingest_spot_check_traces(max_lines: int = 200) -> dict[str, Any]:
    """将 spot_check_traces.jsonl 中未收录行写入 lineage（修复 9D D8 断链的工程接线）。

    每行 trace 生成稳定 digest，去重后追加为 source=spot_check_trace 的谱系条目。
    """
    if not SPOT_CHECK_TRACES_PATH.exists():
        return {"ok": True, "ingested": 0, "skipped": 0, "reason": "no_traces_file"}

    ingested = _load_ingested_spot_ids()
    lines = [ln.strip() for ln in SPOT_CHECK_TRACES_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    tail = lines[-max_lines:] if len(lines) > max_lines else lines
    new_count = 0
    skipped = 0
    for line in tail:
        import hashlib

        digest = hashlib.sha256(line.encode("utf-8")).hexdigest()[:24]
        if digest in ingested:
            skipped += 1
            continue
        try:
            trace_obj = json.loads(line)
        except json.JSONDecodeError:
            skipped += 1
            continue
        suggestion_id = str(uuid.uuid4())
        entry = {
            "suggestion_id": suggestion_id,
            "parent_id": None,
            "created_at": _now(),
            "source": "spot_check_trace",
            "metrics_snapshot": {
                "trace_digest": digest,
                "overall": trace_obj.get("overall"),
                "results": trace_obj.get("results"),
                "changed_files": trace_obj.get("changed_files"),
                "needs_opus_review": trace_obj.get("needs_opus_review"),
                "agent_confidence": trace_obj.get("agent_confidence"),
                "timestamp": trace_obj.get("timestamp"),
            },
            "accepted": None,
            "accepted_at": None,
            "rejected_at": None,
            "applied_at": None,
            "metrics_after": None,
            "evaluated_at": None,
            "status": "pending",
        }
        _append(entry)
        ingested.add(digest)
        new_count += 1
    _save_ingested_spot_ids(ingested)
    return {"ok": True, "ingested": new_count, "skipped": skipped, "total_ingested_ids": len(ingested)}


def ingest_starmap_alignment_report(report: dict[str, Any] | None = None) -> dict[str, Any]:
    """将 starmap_alignment_report 的漂移摘要写入 lineage（source=starmap_drift）。

    去重：同一 `generated_at` 报告只 ingest 一次。
    """
    import hashlib

    report_path = _DATA_ROOT / "governance" / "starmap_alignment_report.json"
    if report is None:
        if not report_path.exists():
            alt = Path(__file__).resolve().parents[2] / "data" / "governance" / "starmap_alignment_report.json"
            if alt.exists():
                report_path = alt
        if not report_path.exists():
            return {"ok": True, "ingested": 0, "reason": "no_report"}
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"ok": False, "reason": "read_failed"}
    if not isinstance(report, dict):
        return {"ok": False, "reason": "invalid_report"}
    total = int(report.get("total_drifts") or 0)
    if total <= 0:
        return {"ok": True, "ingested": 0, "reason": "no_drifts"}
    gen_at = str(report.get("generated_at") or "")
    digest = hashlib.sha256(json.dumps(report.get("counts") or {}, sort_keys=True).encode("utf-8")).hexdigest()[:24]
    dedup_key = f"{gen_at}|{digest}"
    prev = ""
    if INGESTED_STARMAP_DIGEST.exists():
        try:
            prev = INGESTED_STARMAP_DIGEST.read_text(encoding="utf-8").strip()
        except OSError:
            prev = ""
    if prev == dedup_key:
        return {"ok": True, "ingested": 0, "reason": "already_ingested"}
    suggestion_id = str(uuid.uuid4())
    entry = {
        "suggestion_id": suggestion_id,
        "parent_id": None,
        "created_at": _now(),
        "source": "starmap_drift",
        "metrics_snapshot": {
            "type": "starmap_drift",
            "total_drifts": total,
            "counts": report.get("counts"),
            "generated_at": gen_at,
            "hint": "复查 data/governance/starmap_alignment_report.json 与 observability_manifest",
            "recommendation": f"星图双向对齐：total_drifts={total}（见 starmap_alignment_report）",
        },
        "accepted": None,
        "accepted_at": None,
        "rejected_at": None,
        "applied_at": None,
        "metrics_after": None,
        "evaluated_at": None,
        "status": "pending",
    }
    _append(entry)
    try:
        INGESTED_STARMAP_DIGEST.parent.mkdir(parents=True, exist_ok=True)
        INGESTED_STARMAP_DIGEST.write_text(dedup_key, encoding="utf-8")
    except OSError:
        pass
    return {"ok": True, "ingested": 1, "suggestion_id": suggestion_id}


def _infer_decision_level(entry: dict) -> str:
    """推算该条待审批建议的决策级别（与 daemon/evolution_triage.py 分拣规则对齐）。
    返回: "king"（需大王亲断）| "system"（系统可自决）| "info"（仅知会）
    """
    snap = entry.get("metrics_snapshot") or {}
    source = entry.get("source", "")

    if snap.get("needs_opus_review"):
        return "king"
    if isinstance(snap, dict) and snap.get("type") in (
        "maturity_improvement",
        "reliability_improvement",
        "workflow_optimization",
    ):
        pri = snap.get("priority", "")
        return "king" if pri == "high" else "system"
    if source == "spot_check_trace":
        if snap.get("overall") == "pass":
            return "system"
        return "king"
    if source == "auto_queue_promote":
        return "system"
    if source == "starmap_drift":
        return "system"
    return "king"


def _decision_level_label(level: str) -> str:
    """人话标签。"""
    if level == "king":
        return "需大王决策"
    if level == "system":
        return "系统可自决"
    return "仅知会"


def _derive_human_summary(snap: Any) -> str:
    """将 metrics_snapshot 转为一行可读中文摘要（供 gate / API / 硅炁）。"""
    if not isinstance(snap, dict):
        return str(snap)[:120] if snap is not None else ""
    if snap.get("recommendation"):
        return str(snap["recommendation"])[:200]
    if snap.get("trace_digest"):
        overall = snap.get("overall", "")
        conf = snap.get("agent_confidence", "")
        files = snap.get("changed_files") or []
        n_files = len(files) if isinstance(files, (list, tuple)) else 0
        opus = snap.get("needs_opus_review")
        extra = "，需 Opus 复核" if opus else ""
        return (
            f"Spot-check：{overall or '—'}，置信度 {conf if conf is not None else '—'}，涉及 {n_files} 个文件{extra}"
        )[:200]
    if snap.get("type") == "starmap_drift":
        c = snap.get("counts") or {}
        return f"星图漂移 total={snap.get('total_drifts', '')} counts={c}"[:200]
    if snap.get("type"):
        tail = snap.get("description") or snap.get("hint") or ""
        return f"[{snap['type']}] {tail}"[:120]
    if snap.get("kind"):
        return f"[{snap['kind']}] {snap.get('hint', '')}".strip()[:120]
    raw_only = snap.get("raw")
    if isinstance(raw_only, str) and len(snap) <= 3:
        return ("自定义记录：" + raw_only.strip())[:200]
    s = json.dumps(snap, ensure_ascii=False)
    return (s[:100] + "…") if len(s) > 100 else s


def list_pending_lineage_brief(limit: int = 12) -> list[dict[str, Any]]:
    """供 gate / 演化包：待审批谱系摘要（无打印）。"""
    entries = _read_all()
    pending = [e for e in entries if e.get("status") == "pending"]
    pending.sort(key=lambda e: e.get("created_at", ""), reverse=True)
    out: list[dict[str, Any]] = []
    for e in pending[:limit]:
        snap = e.get("metrics_snapshot") or {}
        human = _derive_human_summary(snap)
        dl = _infer_decision_level(e)
        out.append(
            {
                "suggestion_id": e.get("suggestion_id", ""),
                "created_at": e.get("created_at", ""),
                "source": e.get("source", "manual"),
                "summary": human,
                "human_summary": human,
                "decision_level": dl,
                "decision_label": _decision_level_label(dl),
            }
        )
    return out


# ============================================================
# 命令实现
# ============================================================


def cmd_record(payload_json: str | None = None, parent_id: str | None = None) -> None:
    """记录新的进化建议。"""
    metrics_snapshot = {}
    if payload_json:
        try:
            data = json.loads(payload_json)
            if isinstance(data, dict):
                metrics_snapshot = data.get("metrics_snapshot", data)
        except json.JSONDecodeError:
            metrics_snapshot = {"raw": payload_json}

    suggestion_id = str(uuid.uuid4())
    entry = {
        "suggestion_id": suggestion_id,
        "parent_id": parent_id,
        "created_at": _now(),
        "metrics_snapshot": metrics_snapshot,
        "accepted": None,
        "accepted_at": None,
        "rejected_at": None,
        "applied_at": None,
        "metrics_after": None,
        "evaluated_at": None,
        "status": "pending",
    }
    _append(entry)

    result = {"ok": True, "action": "record", "suggestion_id": suggestion_id}
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_accept(suggestion_id: str) -> None:
    """接受建议。"""
    entries = _read_all()
    idx, entry = _find_by_id(entries, suggestion_id)
    if entry is None:
        print(json.dumps({"ok": False, "error": f"未找到: {suggestion_id}"}, ensure_ascii=False))
        sys.exit(1)

    entry["accepted"] = True
    entry["accepted_at"] = _now()
    entry["approved_by"] = "cli_accept"
    entry["status"] = "accepted"
    entries[idx] = entry
    _write_all(entries)

    print(
        json.dumps(
            {"ok": True, "action": "accept", "suggestion_id": entry["suggestion_id"]}, ensure_ascii=False, indent=2
        )
    )


def cmd_reject(suggestion_id: str) -> None:
    """拒绝建议。"""
    entries = _read_all()
    idx, entry = _find_by_id(entries, suggestion_id)
    if entry is None:
        print(json.dumps({"ok": False, "error": f"未找到: {suggestion_id}"}, ensure_ascii=False))
        sys.exit(1)

    entry["accepted"] = False
    entry["rejected_at"] = _now()
    entry["status"] = "rejected"
    entries[idx] = entry
    _write_all(entries)

    print(
        json.dumps(
            {"ok": True, "action": "reject", "suggestion_id": entry["suggestion_id"]}, ensure_ascii=False, indent=2
        )
    )


def cmd_apply(suggestion_id: str, execution_note: str | None = None) -> None:
    """标记建议已应用。"""
    entries = _read_all()
    idx, entry = _find_by_id(entries, suggestion_id)
    if entry is None:
        print(json.dumps({"ok": False, "error": f"未找到: {suggestion_id}"}, ensure_ascii=False))
        sys.exit(1)

    if not entry.get("accepted"):
        print(json.dumps({"ok": False, "error": "建议尚未被接受，不能标记应用"}, ensure_ascii=False))
        sys.exit(1)

    now = _now()
    entry["applied_at"] = now
    entry["status"] = "applied"
    entry["execution_record"] = {
        "applied_at": now,
        "execution_note": (execution_note or "").strip() or None,
        "channel": "evolution_lineage_cli",
    }
    entries[idx] = entry
    _write_all(entries)

    print(
        json.dumps(
            {
                "ok": True,
                "action": "apply",
                "suggestion_id": entry["suggestion_id"],
                "execution_record": entry["execution_record"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def cmd_evaluate(suggestion_id: str, metrics_json: str) -> None:
    """记录应用后的效果指标。"""
    entries = _read_all()
    idx, entry = _find_by_id(entries, suggestion_id)
    if entry is None:
        print(json.dumps({"ok": False, "error": f"未找到: {suggestion_id}"}, ensure_ascii=False))
        sys.exit(1)

    try:
        metrics = json.loads(metrics_json)
    except json.JSONDecodeError:
        metrics = {"raw": metrics_json}

    entry["metrics_after"] = metrics
    entry["evaluated_at"] = _now()
    entry["status"] = "evaluated"
    entries[idx] = entry
    _write_all(entries)

    print(
        json.dumps(
            {"ok": True, "action": "evaluate", "suggestion_id": entry["suggestion_id"]}, ensure_ascii=False, indent=2
        )
    )


def cmd_lineage() -> None:
    """显示演化时间线。"""
    entries = _read_all()
    if not entries:
        print("暂无演化记录。")
        return

    print(f"\n{'='*80}")
    print(f"  演化谱系时间线  |  共 {len(entries)} 条记录")
    print(f"{'='*80}")
    print(f"{'ID':<10} {'状态':<10} {'创建时间':<22} {'Parent':<10} {'指标快照':<20}")
    print("-" * 80)

    for entry in entries:
        sid = entry.get("suggestion_id", "?")[:8]
        status = entry.get("status", "?")
        created = entry.get("created_at", "?")[:19]
        parent = (entry.get("parent_id") or "-")[:8]
        snapshot = json.dumps(entry.get("metrics_snapshot", {}), ensure_ascii=False)
        if len(snapshot) > 18:
            snapshot = snapshot[:15] + "..."

        # 状态颜色标记
        status_display = {
            "pending": "⏳ 待定",
            "accepted": "✓ 接受",
            "rejected": "✗ 拒绝",
            "applied": "⚡ 已用",
            "evaluated": "📊 已评",
        }.get(status, status)

        print(f"{sid:<10} {status_display:<10} {created:<22} {parent:<10} {snapshot:<20}")

    # 摘要
    status_counts = {}
    for entry in entries:
        s = entry.get("status", "unknown")
        status_counts[s] = status_counts.get(s, 0) + 1

    print("-" * 80)
    counts_str = " | ".join(f"{k}: {v}" for k, v in sorted(status_counts.items()))
    print(f"  状态分布: {counts_str}")
    print(f"{'='*80}\n")


def cmd_auto_scan() -> None:
    """自动扫描 711 成熟度 + 执行日志，生成改进提案。

    零外部 LLM 调用——基于规则引擎分析现有数据。
    预算限制：单次分析 ≤1500 tokens 输入（只读取最近 50 条日志摘要）。
    安全约束：提案必须经人工审批(1人审批铁律)才能 apply。
    """
    # 1. 读取 711 成熟度数据
    maturity_file = BASE_DIR / "data" / "governance" / "711_maturity_scores.json"
    maturity_data = {}
    if maturity_file.exists():
        try:
            maturity_data = json.loads(maturity_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass

    # 2. 读取最近 50 条路由日志（预算控制）
    from utils.storage_roots import get_king_evolution_root as _gk
    # P3 拆桥(2026-09-05): 热根统一寻址, 原硬编 BASE_DIR / "data" / "king_evolution"
    routing_log = _gk() / "agent_routing_log.jsonl"
    recent_logs: list[dict] = []
    if routing_log.exists():
        try:
            all_lines = routing_log.read_text(encoding="utf-8").splitlines()
            for line in all_lines[-50:]:
                line = line.strip()
                if line:
                    try:
                        recent_logs.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        except OSError:
            pass

    # 3. 分析模式（规则引擎）
    proposals = []

    # 3a. 711 成熟度低分模块
    modules = maturity_data.get("modules", maturity_data.get("scores", {}))
    if isinstance(modules, dict):
        for mod_id, scores in modules.items():
            if isinstance(scores, dict):
                total = scores.get("total", scores.get("score", 0))
                if isinstance(total, (int, float)) and total < 50:
                    proposals.append(
                        {
                            "type": "maturity_improvement",
                            "target": mod_id,
                            "current_score": total,
                            "recommendation": f"模块 {mod_id} 成熟度 {total} < 50，建议优先加强治理能力",
                            "priority": "high" if total < 30 else "medium",
                        }
                    )

    # 3b. 路由模式异常
    failed_returns = [l for l in recent_logs if l.get("event") == "return" and l.get("status") == "failed"]
    if len(failed_returns) >= 3:
        # 统计哪个 agent 失败最多
        fail_agents: dict[str, int] = {}
        for fr in failed_returns:
            aid = fr.get("agent", "unknown")
            fail_agents[aid] = fail_agents.get(aid, 0) + 1
        worst = max(fail_agents.items(), key=lambda x: x[1])
        proposals.append(
            {
                "type": "reliability_improvement",
                "target": worst[0],
                "failure_count": worst[1],
                "recommendation": f"智能体 {worst[0]} 近期失败 {worst[1]} 次，建议检查技能定义或降级策略",
                "priority": "high",
            }
        )

    # 3c. 治理门禁频繁触发
    gate_blocks = [l for l in recent_logs if l.get("event") == "gate" and "governance" in str(l)]
    force_returns = [l for l in recent_logs if l.get("event") == "force_return"]
    if len(force_returns) >= 5:
        proposals.append(
            {
                "type": "workflow_optimization",
                "target": "routing_discipline",
                "force_return_count": len(force_returns),
                "recommendation": f"近期强制回归 {len(force_returns)} 次，建议优化路由纪律或引入编排链",
                "priority": "medium",
            }
        )

    # 3d. 同一区域 24h 内最多 apply 1 次（防震荡检查）
    existing = _read_all()
    recent_applied = [
        e
        for e in existing
        if e.get("status") == "applied" and e.get("applied_at", "") >= datetime.now(timezone.utc).isoformat()[:10]
    ]

    # 3e. 认知盲区扫描（破无明引擎驱动）
    try:
        summary_path = BASE_DIR / "data" / "governance" / "unknown_unknowns_summary.json"
        if summary_path.exists():
            uu = json.loads(summary_path.read_text(encoding="utf-8"))
            drift = uu.get("drift_issues", 0)
            orphans = uu.get("orphan_issues", 0)
            blind = uu.get("blind_spot_issues", 0)

            if drift > 50:
                proposals.append(
                    {
                        "type": "cognitive_blind_spot",
                        "target": "doc_code_drift",
                        "issue_count": drift,
                        "recommendation": f"文档与代码漂移 {drift} 处，建议集中修复文档中的过期路径/API 引用",
                        "priority": "medium",
                    }
                )
            if orphans > 30:
                proposals.append(
                    {
                        "type": "cognitive_blind_spot",
                        "target": "orphaned_artifacts",
                        "issue_count": orphans,
                        "recommendation": f"发现 {orphans} 个孤儿产物（代码/配置/文档），建议清理或重新注册",
                        "priority": "low",
                    }
                )
            if blind > 50:
                proposals.append(
                    {
                        "type": "cognitive_blind_spot",
                        "target": "undeclared_blind_spots",
                        "issue_count": blind,
                        "recommendation": f"盲区探针发现 {blind} 个未声明能力/图谱缺失/配置落差，建议同步 manifest 与图谱",
                        "priority": "medium",
                    }
                )
    except Exception:
        pass

    # 4. 将提案写入 lineage
    recorded_ids = []
    for proposal in proposals:
        suggestion_id = str(uuid.uuid4())
        entry = {
            "suggestion_id": suggestion_id,
            "parent_id": None,
            "created_at": _now(),
            "source": "auto_scan",
            "metrics_snapshot": proposal,
            "accepted": None,
            "accepted_at": None,
            "rejected_at": None,
            "applied_at": None,
            "metrics_after": None,
            "evaluated_at": None,
            "status": "pending",
        }
        _append(entry)
        recorded_ids.append(suggestion_id[:8])

    result = {
        "ok": True,
        "action": "auto_scan",
        "proposals_generated": len(proposals),
        "proposal_ids": recorded_ids,
        "scan_summary": {
            "maturity_modules_scanned": len(modules) if isinstance(modules, dict) else 0,
            "recent_logs_analyzed": len(recent_logs),
            "failed_returns": len(failed_returns),
            "force_returns": len(force_returns),
            "recent_applied_today": len(recent_applied),
        },
        "proposals": proposals,
        "hint": "提案已写入谱系，须经大王 --accept → --apply 审批后方可执行（1人审批铁律）",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_list_pending() -> None:
    """列出所有待审批（pending）建议，JSON 输出供 API / 前端消费。"""
    entries = _read_all()
    pending = [e for e in entries if e.get("status") == "pending"]
    pending.sort(key=lambda e: e.get("created_at", ""), reverse=True)

    result = {
        "ok": True,
        "pending_count": len(pending),
        "pending": [
            {
                "suggestion_id": e.get("suggestion_id", ""),
                "created_at": e.get("created_at", ""),
                "source": e.get("source", "manual"),
                "metrics_snapshot": e.get("metrics_snapshot", {}),
                "parent_id": e.get("parent_id"),
                "human_summary": _derive_human_summary(e.get("metrics_snapshot") or {}),
                "decision_level": _infer_decision_level(e),
                "decision_label": _decision_level_label(_infer_decision_level(e)),
            }
            for e in pending
        ],
    }
    if not pending:
        result["empty_reason"] = "not_applicable"
    print(json.dumps(result, ensure_ascii=False, indent=2))


def programmatic_accept(suggestion_id: str, approved_by: str = "daemon_triage") -> dict[str, Any]:
    """程序化接受建议（供守护进程分拣，无 print）。"""
    entries = _read_all()
    idx, entry = _find_by_id(entries, suggestion_id)
    if entry is None:
        return {"ok": False, "error": f"未找到: {suggestion_id}"}
    entry["accepted"] = True
    entry["accepted_at"] = _now()
    entry["approved_by"] = approved_by
    entry["status"] = "accepted"
    entries[idx] = entry
    _write_all(entries)
    return {"ok": True, "action": "accept", "suggestion_id": entry["suggestion_id"]}


def programmatic_reject(suggestion_id: str, reason: str = "") -> dict[str, Any]:
    """程序化拒绝建议（供守护进程分拣，无 print）。"""
    entries = _read_all()
    idx, entry = _find_by_id(entries, suggestion_id)
    if entry is None:
        return {"ok": False, "error": f"未找到: {suggestion_id}"}
    entry["accepted"] = False
    entry["rejected_at"] = _now()
    entry["reject_reason"] = (reason or "").strip() or None
    entry["status"] = "rejected"
    entries[idx] = entry
    _write_all(entries)
    return {"ok": True, "action": "reject", "suggestion_id": entry["suggestion_id"]}


def programmatic_apply(
    suggestion_id: str,
    execution_note: str | None = None,
    channel: str = "daemon_triage",
) -> dict[str, Any]:
    """程序化标记已应用（供守护进程分拣，无 print）。"""
    entries = _read_all()
    idx, entry = _find_by_id(entries, suggestion_id)
    if entry is None:
        return {"ok": False, "error": f"未找到: {suggestion_id}"}
    if not entry.get("accepted"):
        return {"ok": False, "error": "建议尚未被接受，不能标记应用"}
    now = _now()
    entry["applied_at"] = now
    entry["status"] = "applied"
    entry["execution_record"] = {
        "applied_at": now,
        "execution_note": (execution_note or "").strip() or None,
        "channel": channel,
    }
    entries[idx] = entry
    _write_all(entries)
    return {"ok": True, "action": "apply", "suggestion_id": entry["suggestion_id"]}


def cmd_stats() -> None:
    """统计摘要。"""
    entries = _read_all()

    total = len(entries)
    accepted = sum(1 for e in entries if e.get("accepted") is True)
    rejected = sum(1 for e in entries if e.get("accepted") is False)
    pending = sum(1 for e in entries if e.get("accepted") is None)
    applied = sum(1 for e in entries if e.get("applied_at"))
    evaluated = sum(1 for e in entries if e.get("evaluated_at"))

    acceptance_rate = round(accepted / (accepted + rejected) * 100, 1) if (accepted + rejected) > 0 else 0
    application_rate = round(applied / accepted * 100, 1) if accepted > 0 else 0
    # 2026-09-28 口径修正：历史批次存在“接受→评估”跳步结案（应用时间不可考、applied_at 留空），
    # evaluated 可 > applied 致原公式（evaluated/applied）出现 600% 荒谬值；分母改用 accepted
    # （语义=“接受建议的评估覆盖率”）。
    evaluation_rate = round(evaluated / accepted * 100, 1) if accepted > 0 else 0

    result = {
        "total": total,
        "pending": pending,
        "accepted": accepted,
        "rejected": rejected,
        "applied": applied,
        "evaluated": evaluated,
        "acceptance_rate_pct": acceptance_rate,
        "application_rate_pct": application_rate,
        "evaluation_rate_pct": evaluation_rate,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="SIQQIS_CORE-EVO-1: 演化谱系追踪")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--lineage", action="store_true", help="显示演化时间线")
    group.add_argument("--record", nargs="?", const="{}", help="记录新建议（可附 JSON）")
    group.add_argument("--accept", metavar="ID", help="接受建议")
    group.add_argument("--reject", metavar="ID", help="拒绝建议")
    group.add_argument("--apply", metavar="ID", dest="apply_id", help="标记已应用")
    group.add_argument("--evaluate", nargs=2, metavar=("ID", "JSON"), help="记录效果评估")
    group.add_argument("--list-pending", action="store_true", dest="list_pending", help="列出待审批建议（JSON）")
    group.add_argument("--stats", action="store_true", help="统计摘要")
    group.add_argument("--auto-scan", action="store_true", dest="auto_scan", help="自动扫描 711 + 日志生成改进提案")
    group.add_argument(
        "--ingest-spot-check",
        action="store_true",
        dest="ingest_spot_check",
        help="将 spot_check_traces 未收录行写入 lineage（JSON 输出）",
    )
    group.add_argument(
        "--ingest-starmap",
        action="store_true",
        dest="ingest_starmap",
        help="将 starmap_alignment_report 漂移摘要写入 lineage（source=starmap_drift）",
    )

    parser.add_argument("--parent", default=None, help="父建议 ID（用于 --record）")
    parser.add_argument(
        "--execution-note",
        default=None,
        dest="execution_note",
        help="与 --apply 同时使用时写入 execution_record",
    )

    args = parser.parse_args()

    if args.auto_scan:
        cmd_auto_scan()
    elif getattr(args, "ingest_spot_check", False):
        result = ingest_spot_check_traces()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif getattr(args, "ingest_starmap", False):
        result = ingest_starmap_alignment_report()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.list_pending:
        cmd_list_pending()
    elif args.lineage:
        cmd_lineage()
    elif args.record is not None:
        cmd_record(payload_json=args.record, parent_id=args.parent)
    elif args.accept:
        cmd_accept(args.accept)
    elif args.reject:
        cmd_reject(args.reject)
    elif args.apply_id:
        cmd_apply(args.apply_id, execution_note=args.execution_note)
    elif args.evaluate:
        cmd_evaluate(args.evaluate[0], args.evaluate[1])
    elif args.stats:
        cmd_stats()


if __name__ == "__main__":
    main()
